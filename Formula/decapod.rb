class Decapod < Formula
  desc "Local-first governance for coding agents"
  homepage "https://decapodlabs.ai/docs/decapod/"
  version "0.206.0"
  license "MIT"

  on_macos do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-apple-darwin.tar.xz"
      sha256 "2539915a1cb051ffcea532a503e1584c0a88274fee2f5223eafcd12c419dfde1"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-apple-darwin.tar.xz"
      sha256 "c5cbf480ab2f4437f9ec2ce41248cd3528a07aa3fbea383c6ecfe726af342b60"
    end
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-unknown-linux-gnu.tar.xz"
      sha256 "c55467abbacd26698d159d9f78d95c6662800c84a7313246e8c2231e8b9d0443"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-unknown-linux-gnu.tar.xz"
      sha256 "c9751b3ad04c983b5e023540fa59baa1fda5debf62721220742d3914c4cf3c04"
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
