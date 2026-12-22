class Decapod < Formula
  desc "Local-first governance for coding agents"
  homepage "https://decapodlabs.ai/docs/decapod/"
  version "0.198.3"
  license "MIT"

  on_macos do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-apple-darwin.tar.xz"
      sha256 "8e5aafeab593f44e381413cc4b00496e56a679848a81251a1382d6b9aa42f32c"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-apple-darwin.tar.xz"
      sha256 "88542e409f8e4b843fcce5861116b78cad3af722ddd97ee9e6ea5dd31871eb3e"
    end
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-unknown-linux-gnu.tar.xz"
      sha256 "f34fd8fd2708d10f2de04f964e3b9813174efa437c7824e9f4867a57636647a9"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-unknown-linux-gnu.tar.xz"
      sha256 "00d68bab8213c87e9bbb0f6d1a8ddd7fa035c6ca19a4469847590255b2da1a8b"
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
