class Decapod < Formula
  desc "Local-first governance for coding agents"
  homepage "https://decapodlabs.ai/docs/decapod/"
  version "0.203.0"
  license "MIT"

  on_macos do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-apple-darwin.tar.xz"
      sha256 "053c246d0efbc7f9d9c4a7eb819348e0ef12ae7b0d4c557708d8f15ee524d69a"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-apple-darwin.tar.xz"
      sha256 "68372b66029335eca34f5d1732a2c8119670fa0d90c4be83804cebbf20303040"
    end
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-unknown-linux-gnu.tar.xz"
      sha256 "d18b5d8dddffb573f0aeb4427b213e545603921339158ebca9a01fdeffa125ab"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-unknown-linux-gnu.tar.xz"
      sha256 "aed376709eabf4872dd371b730581ad7742ded06601e99ab64b9f46be620a6ac"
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
