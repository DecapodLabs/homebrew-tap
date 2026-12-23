class Decapod < Formula
  desc "Local-first governance for coding agents"
  homepage "https://decapodlabs.ai/docs/decapod/"
  version "0.200.0"
  license "MIT"

  on_macos do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-apple-darwin.tar.xz"
      sha256 "258e1754bfa67bc8624ffbaf7a23dd48121827154fc6a8b8f0c3783905d74c51"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-apple-darwin.tar.xz"
      sha256 "6741936bb96d100dc8401192fd4640f07699d7fd047d45d68fb9251a995de589"
    end
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-unknown-linux-gnu.tar.xz"
      sha256 "7d5505fdba42f955700878acdebd08d41d4e3cae5826ef3503e45d2386ac4584"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-unknown-linux-gnu.tar.xz"
      sha256 "b3ddbd2d2d81e79960c779e4b61855cffc46a326197754d7367fc3028f98b3b8"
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
