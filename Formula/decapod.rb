class Decapod < Formula
  desc "Local-first governance for coding agents"
  homepage "https://decapodlabs.ai/docs/decapod/"
  version "0.203.3"
  license "MIT"

  on_macos do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-apple-darwin.tar.xz"
      sha256 "34f4b8361ce6fa588de7a03514a11b3f46d8df4a7b0b40146ece83e7105fd371"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-apple-darwin.tar.xz"
      sha256 "d05caf7b807ec7cce3a5eec3a6f98fa125f96c579923432467d0c908db69c9b9"
    end
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-unknown-linux-gnu.tar.xz"
      sha256 "5cb1f7fc0bf1e35d0825bfc327e0d1b7fad90e079b7ffc9371cc1fbc8ab0bfb7"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-unknown-linux-gnu.tar.xz"
      sha256 "88eb3754c203b20d89f9dce7f6233880ddec1fa75295995bf6a6884bce16daeb"
    end
  end

  depends_on "decapodlabs/tap/memoria"

  def install
    bin.install "decapod"
  end

  test do
    require "json"

    assert_match "Decapod version: #{version}\n", shell_output("#{bin}/decapod system version")
    memoria_info = JSON.parse(shell_output("#{Formula["decapodlabs/tap/memoria"].opt_bin}/memoria --version"))
    assert_equal "memoria", memoria_info.fetch("name")
    system bin/"decapod", "init", "--headless"
    assert_path_exists testpath/".decapod/config.toml"
    assert_path_exists testpath/"AGENTS.md"
  end
end
