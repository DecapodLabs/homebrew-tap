class Decapod < Formula
  desc "Local-first governance for coding agents"
  homepage "https://decapodlabs.ai/docs/decapod/"
  version "0.199.0"
  license "MIT"

  on_macos do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-apple-darwin.tar.xz"
      sha256 "b777b724cbcd55a122c46a9de47c2481ae19f8671470592e016548f238307c4e"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-apple-darwin.tar.xz"
      sha256 "d93468d10da25626ba5279679985e8110876f7bbab4924fe57e61989dba308f8"
    end
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-unknown-linux-gnu.tar.xz"
      sha256 "68dfe888e85db54288eb2aef0f154d70ce90f4bb00388a735e80049020181457"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-unknown-linux-gnu.tar.xz"
      sha256 "bc6e9284d6c6ef5a742d177aeea3c629c5035abba51118607ac07cdad46187d7"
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
