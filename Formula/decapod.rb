class Decapod < Formula
  desc "Local-first governance for coding agents"
  homepage "https://decapodlabs.ai/docs/decapod/"
  version "0.201.1"
  license "MIT"

  on_macos do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-apple-darwin.tar.xz"
      sha256 "475e65014801f2c047018477e8e31b949709b36ecdb634768b9635f34a2399cb"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-apple-darwin.tar.xz"
      sha256 "52a82dfabffd165d67737b23406334e8442f1c8b51028d68ca5d0927c7d95a12"
    end
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-unknown-linux-gnu.tar.xz"
      sha256 "55de785e835bc3959d839fb6cfecda51b308ea807b3b26f92ed7a25ece5cf683"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-unknown-linux-gnu.tar.xz"
      sha256 "1f7fb05280a51ae28c720a70c6ffeafccf18cc10f588ec5cd90a9340671d3fc4"
    end
  end

  def install
    bin.install "decapod"
  end

  test do
    assert_match "Decapod version: #{version}\n", shell_output("#{bin}/decapod system version")
    system bin/"decapod", "init", "--headless"
    assert_path_exists testpath/".decapod/config.toml"
    assert_path_exists testpath/"AGENTS.md"
  end
end
