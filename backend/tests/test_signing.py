"""Optional code signing for the Windows build (``installer/signing.py`` and its use in ``installer/build.py``)."""

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "installer"))
import build  # noqa: E402
import signing  # noqa: E402

TOOL = Path("C:/Kits/signtool.exe")
THUMB = "0123456789abcdef0123456789ABCDEF01234567"


def test_nothing_configured_means_unsigned():
    assert signing.signer_from_env({}, signtool=TOOL) is None
    assert build.resolve_signer("auto", env={}) is None
    assert build.iscc_sign_args(None) == []


def test_require_and_off():
    with pytest.raises(SystemExit, match="no signing configured"):
        build.resolve_signer("require", env={})
    assert build.resolve_signer("off", env={"OPENAUTEUR_SIGN_CERT_SHA1": THUMB}) is None


def test_certificate_store_signer_is_an_argument_list_with_timestamp():
    signer = signing.signer_from_env({"OPENAUTEUR_SIGN_CERT_SHA1": THUMB}, signtool=TOOL)
    cmd = signer.command(Path("C:/out dir/OpenAuteur.exe"))
    assert cmd[:4] == [str(TOOL), "sign", "/sha1", THUMB]
    assert cmd[cmd.index("/fd") + 1] == "SHA256" and cmd[cmd.index("/td") + 1] == "SHA256"
    assert cmd[cmd.index("/tr") + 1] == signing.DEFAULT_TIMESTAMP
    assert cmd[-1] == str(Path("C:/out dir/OpenAuteur.exe"))  # one argument, spaces and all


def test_thumbprint_must_be_sha1_hex():
    with pytest.raises(signing.SigningError, match="40-character"):
        signing.signer_from_env({"OPENAUTEUR_SIGN_CERT_SHA1": "not-a-thumbprint"}, signtool=TOOL)


def test_azure_trusted_signing(tmp_path):
    dlib, meta = tmp_path / "Azure.CodeSigning.Dlib.dll", tmp_path / "metadata.json"
    dlib.write_bytes(b""), meta.write_text("{}")
    signer = signing.signer_from_env({"OPENAUTEUR_SIGN_DLIB": str(dlib), "OPENAUTEUR_SIGN_METADATA": str(meta)},
                                     signtool=TOOL)
    cmd = signer.command(Path("a.exe"))
    assert signer.mode == "azure" and cmd[cmd.index("/dlib") + 1] == str(dlib) and cmd[cmd.index("/dmdf") + 1] == str(meta)
    assert cmd[cmd.index("/tr") + 1] == signing.AZURE_TIMESTAMP
    with pytest.raises(signing.SigningError, match="both"):
        signing.signer_from_env({"OPENAUTEUR_SIGN_DLIB": str(dlib)}, signtool=TOOL)
    with pytest.raises(signing.SigningError, match="doesn't exist"):
        signing.signer_from_env({"OPENAUTEUR_SIGN_DLIB": str(dlib), "OPENAUTEUR_SIGN_METADATA": "nope.json"},
                                signtool=TOOL)


def test_custom_command_and_its_inno_form():
    template = ["C:/Program Files/signer/sign.exe", "--key", "pa$s", "{file}"]
    signer = signing.signer_from_env({"OPENAUTEUR_SIGN_COMMAND": json.dumps(template)})
    assert signer.mode == "custom" and signer.command(Path("x.exe"))[-1] == "x.exe"
    # Inno: quoted program path, literal $ doubled, the file as $f.
    assert signer.inno_command() == '"C:/Program Files/signer/sign.exe" --key pa$$s $f'
    args = build.iscc_sign_args(signer)
    assert args == [f"/Soasign={signer.inno_command()}", "/DSign=1"]


@pytest.mark.parametrize("value, message", [
    ("sign.exe {file}", "JSON list"), ('["sign.exe"]', "{file}"), ("[]", "list of strings"), ("[1]", "list of strings"),
])
def test_custom_command_is_validated(value, message):
    with pytest.raises(signing.SigningError, match=message):
        signing.signer_from_env({"OPENAUTEUR_SIGN_COMMAND": value})


def test_only_one_signing_method():
    with pytest.raises(signing.SigningError, match="only one"):
        signing.signer_from_env({"OPENAUTEUR_SIGN_CERT_SHA1": THUMB, "OPENAUTEUR_SIGN_COMMAND": '["s", "{file}"]'},
                                signtool=TOOL)
    with pytest.raises(SystemExit, match="misconfigured"):
        build.resolve_signer("auto", env={"OPENAUTEUR_SIGN_CERT_SHA1": "bad"})


def test_missing_signtool_is_reported(tmp_path):
    env = {"OPENAUTEUR_SIGN_CERT_SHA1": THUMB, "OPENAUTEUR_SIGNTOOL": str(tmp_path / "missing.exe")}
    with pytest.raises(signing.SigningError, match="signtool.exe was not found"):
        signing.signer_from_env(env)


def test_sign_command_is_not_printed(capsys, monkeypatch):
    monkeypatch.setattr(build.subprocess, "run", lambda *a, **k: None)
    build.run(["ISCC.exe", "/Soasign=sign.exe --password hunter2 $f", "x.iss"])
    out = capsys.readouterr().out
    assert "hunter2" not in out and "/Soasign=<sign command>" in out


def test_iss_files_sign_setup_and_uninstaller_only_when_asked():
    for name in ("OpenAuteur.iss", "OpenAuteur-desktop.iss"):
        iss = (REPO / "installer" / name).read_text(encoding="utf-8")
        block = iss[iss.index("#ifdef Sign"):iss.index("#endif", iss.index("#ifdef Sign"))]
        assert "SignTool=oasign" in block and "SignedUninstaller=yes" in block
