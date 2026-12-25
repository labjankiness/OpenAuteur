# Homebrew cask for the OpenAuteur Mac app (Apple Silicon). Lives in the tap repo
# labjankiness/homebrew-openauteur as Casks/openauteur.rb; this copy is the source of truth.
#   brew install --cask labjankiness/openauteur/openauteur
# Always fetches the newest release's fixed-name DMG, so the tap never needs editing per release.
# The app also announces new versions itself; `brew upgrade --cask --greedy openauteur` updates it.
cask "openauteur" do
  version :latest
  sha256 :no_check

  url "https://github.com/labjankiness/OpenAuteur/releases/latest/download/OpenAuteur-mac.dmg",
      verified: "github.com/labjankiness/OpenAuteur/"
  name "OpenAuteur"
  desc "Open-source AI video studio that runs on your own GPU"
  homepage "https://github.com/labjankiness/OpenAuteur"

  depends_on arch: :arm64
  depends_on macos: ">= :monterey"
  depends_on formula: "ffmpeg-full"  # plain ffmpeg has no drawtext (captions)
  depends_on formula: "python@3.12"

  app "OpenAuteur.app"

  caveats <<~EOS
    OpenAuteur is not notarised by Apple. If macOS blocks the first start, open
    System Settings -> Privacy & Security and click "Open Anyway".
    Chat model: install Ollama (brew install ollama && brew services start ollama).
  EOS

  zap trash: [
    "~/Library/Application Support/OpenAuteur",
    "~/Library/Logs/OpenAuteur",
  ]
end
