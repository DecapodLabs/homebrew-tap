class Decapod < Formula
  desc "Local-first governance for coding agents"
  homepage "https://decapodlabs.ai/docs/decapod/"
  version "0.207.0"
  license "MIT"

  on_macos do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-apple-darwin.tar.xz"
      sha256 "853bbbf9d7d86735d09ca25ff17462e6a9ecd2a52a10ef2193b66cee40a32d71"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-apple-darwin.tar.xz"
      sha256 "61876b1bce8abb795b6a6a5f2810ae3a599dbbda908da4b84b97c9be22faffb8"
    end
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-unknown-linux-gnu.tar.xz"
      sha256 "33d2b51c7e362e0f8a9fb0e4ae5afd601b655f3453df01c692b4b6ffb2f0f5ad"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-unknown-linux-gnu.tar.xz"
      sha256 "fd5904397fbbfa99952a8f1908d52e2ff7672805a57bf808f5b10554d4ffb34c"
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
