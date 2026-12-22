class Decapod < Formula
  desc "Local-first governance for coding agents"
  homepage "https://decapodlabs.ai/docs/decapod/"
  version "0.198.2"
  license "MIT"

  on_macos do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-apple-darwin.tar.xz"
      sha256 "18a355696a4db6d3b2bcfc85ba5f69fb35fbe70fbc43dccc4f285ff117d387c1"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-apple-darwin.tar.xz"
      sha256 "acd61363ab01b1c62f826eefc737fa9c859152cbaff0c76c5a69c21e837407d1"
    end
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-unknown-linux-gnu.tar.xz"
      sha256 "4c00f55029d70c09127440f8c40775bdc54c25e3b1cb7384a48918e8cb2cc096"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-unknown-linux-gnu.tar.xz"
      sha256 "fd15c227c39a4f1df8e908359c913a1895a93ffc1c5bd9eb4a634755f3234d76"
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
