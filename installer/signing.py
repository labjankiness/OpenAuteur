"""Optional Authenticode signing for the Windows build (used by ``installer/build.py``).

Signing is configured only through environment variables, so no certificate detail or secret ever lands in the
repository. Pick one:

* ``OPENAUTEUR_SIGN_CERT_SHA1``: the thumbprint of a code-signing certificate in your Windows certificate store
  (OV/EV certificates on a hardware token or imported from a .pfx). Uses ``signtool sign /sha1``.
* ``OPENAUTEUR_SIGN_DLIB`` + ``OPENAUTEUR_SIGN_METADATA``: Azure Trusted Signing. The path to
  ``Azure.CodeSigning.Dlib.dll`` and to your ``metadata.json`` (endpoint, account, certificate profile); sign in
  with ``az login`` first. Uses ``signtool sign /dlib ... /dmdf ...``.
* ``OPENAUTEUR_SIGN_COMMAND``: any other signer, as a JSON list of arguments with ``{file}`` where the file goes,
  e.g. ``["jsign", "--storetype", "...", "{file}"]``. You are responsible for its timestamping.
  Put no password or token in it: Inno Setup prints its sign command in the build log. Let the signer read
  secrets from its own environment variables or credential store instead.

Optional: ``OPENAUTEUR_SIGN_TIMESTAMP`` (RFC 3161 server; defaults to DigiCert's, or Microsoft's for Azure) and
``OPENAUTEUR_SIGNTOOL`` (path to ``signtool.exe`` if it isn't on PATH or in the Windows 10/11 SDK folder).

Commands are argument lists, never a shell string (CLAUDE.md rule 6). Inno Setup is the one place that needs a
single command line (its ``/S`` sign tool, which also signs the uninstaller it generates); that line is built
with ``subprocess.list2cmdline`` from the same list.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

FILE_PLACEHOLDER = "{file}"
DEFAULT_TIMESTAMP = "http://timestamp.digicert.com"
AZURE_TIMESTAMP = "http://timestamp.acs.microsoft.com"
DESCRIPTION = "OpenAuteur"
URL = "https://github.com/labjankiness/OpenAuteur"


class SigningError(RuntimeError):
    pass


@dataclass(frozen=True)
class Signer:
    mode: str  # "store", "azure" or "custom"
    template: tuple[str, ...]  # the command, with FILE_PLACEHOLDER where the file goes

    def command(self, file: Path) -> list[str]:
        return [str(file) if part == FILE_PLACEHOLDER else part for part in self.template]

    def inno_command(self) -> str:
        """The command line for ISCC's ``/S<name>=<command>``: Inno substitutes ``$f`` (the quoted file name)
        and needs a literal ``$`` written as ``$$``."""
        parts = [part.replace("$", "$$") for part in self.template]
        line = subprocess.list2cmdline([p for p in parts if p != FILE_PLACEHOLDER])
        return line + " $f" if FILE_PLACEHOLDER in self.template else line


def find_signtool(env: Mapping[str, str] = os.environ) -> Optional[Path]:
    if env.get("OPENAUTEUR_SIGNTOOL"):
        path = Path(env["OPENAUTEUR_SIGNTOOL"])
        return path if path.is_file() else None
    found = shutil.which("signtool")
    if found:
        return Path(found)
    kits = Path(env.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits" / "10" / "bin"
    candidates = sorted(kits.glob("10.*/x64/signtool.exe"), key=lambda p: [int(x) for x in p.parent.parent.name.split(".") if x.isdigit()])
    return candidates[-1] if candidates else None


def signer_from_env(env: Mapping[str, str] = os.environ, signtool: Optional[Path] = None) -> Optional[Signer]:
    """The configured signer, or None when signing isn't set up. Raises SigningError on a half-done setup."""
    custom = env.get("OPENAUTEUR_SIGN_COMMAND", "").strip()
    thumbprint = env.get("OPENAUTEUR_SIGN_CERT_SHA1", "").replace(" ", "").strip()
    dlib, metadata = env.get("OPENAUTEUR_SIGN_DLIB", "").strip(), env.get("OPENAUTEUR_SIGN_METADATA", "").strip()
    chosen = [name for name, on in (("OPENAUTEUR_SIGN_COMMAND", custom), ("OPENAUTEUR_SIGN_CERT_SHA1", thumbprint),
                                    ("OPENAUTEUR_SIGN_DLIB", dlib or metadata)) if on]
    if not chosen:
        return None
    if len(chosen) > 1:
        raise SigningError("Set only one way of signing, not " + " and ".join(chosen) + ".")
    if custom:
        try:
            template = json.loads(custom)
        except json.JSONDecodeError as exc:
            raise SigningError(f"OPENAUTEUR_SIGN_COMMAND is not a JSON list: {exc}") from None
        if not (isinstance(template, list) and template and all(isinstance(p, str) for p in template)):
            raise SigningError("OPENAUTEUR_SIGN_COMMAND must be a JSON list of strings.")
        if FILE_PLACEHOLDER not in template:
            raise SigningError(f"OPENAUTEUR_SIGN_COMMAND needs a {FILE_PLACEHOLDER} argument for the file to sign.")
        return Signer("custom", tuple(template))
    tool = signtool or find_signtool(env)
    if tool is None:
        raise SigningError("signtool.exe was not found: install the Windows SDK's signing tools, or set "
                           "OPENAUTEUR_SIGNTOOL to its path.")
    common = ["/fd", "SHA256", "/td", "SHA256", "/d", DESCRIPTION, "/du", URL]
    if thumbprint:
        if len(thumbprint) != 40 or any(c not in "0123456789abcdefABCDEF" for c in thumbprint):
            raise SigningError("OPENAUTEUR_SIGN_CERT_SHA1 must be the 40-character certificate thumbprint.")
        ts = env.get("OPENAUTEUR_SIGN_TIMESTAMP") or DEFAULT_TIMESTAMP
        return Signer("store", (str(tool), "sign", "/sha1", thumbprint, "/tr", ts, *common, FILE_PLACEHOLDER))
    if not (dlib and metadata):
        raise SigningError("Azure Trusted Signing needs both OPENAUTEUR_SIGN_DLIB and OPENAUTEUR_SIGN_METADATA.")
    for name, value in (("OPENAUTEUR_SIGN_DLIB", dlib), ("OPENAUTEUR_SIGN_METADATA", metadata)):
        if not Path(value).is_file():
            raise SigningError(f"{name} points to a file that doesn't exist: {value}")
    ts = env.get("OPENAUTEUR_SIGN_TIMESTAMP") or AZURE_TIMESTAMP
    return Signer("azure", (str(tool), "sign", "/dlib", dlib, "/dmdf", metadata, "/tr", ts, *common, FILE_PLACEHOLDER))


def signature_status(file: Path) -> str:
    """Windows' verdict on the file's signature: Valid, NotSigned, HashMismatch, UnknownError (e.g. an untrusted
    root), ... The path goes through an environment variable, not the command text."""
    script = "(Get-AuthenticodeSignature -LiteralPath $env:OA_SIGNED_FILE).Status.ToString()"
    result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                            env={**os.environ, "OA_SIGNED_FILE": str(file)}, capture_output=True, text=True,
                            timeout=300)
    return result.stdout.strip() or "Unknown"


def sign_file(signer: Signer, file: Path) -> str:
    """Sign ``file`` and return its signature status; raise if Windows sees no usable signature afterwards."""
    print(f"[build] signing {file.name}", flush=True)  # never print the command: a custom one may carry a secret
    result = subprocess.run(signer.command(file), capture_output=True, text=True)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()[-1:] or ["no output"]
        raise SigningError(f"signing {file.name} failed (exit {result.returncode}): {detail[0]}")
    status = signature_status(file)
    if status in {"NotSigned", "HashMismatch", "NotSupportedFileFormat", "Incompatible"}:
        raise SigningError(f"{file.name} is not properly signed after signing: {status}")
    if status != "Valid":
        print(f"[build] warning: {file.name} is signed but Windows reports {status} "
              "(expected for a test certificate; a real one must report Valid).", flush=True)
    return status
