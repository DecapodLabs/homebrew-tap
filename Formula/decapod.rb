class Decapod < Formula
  desc "Local-first governance for coding agents"
  homepage "https://decapodlabs.ai/docs/decapod/"
  version "0.203.2"
  license "MIT"

  on_macos do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-apple-darwin.tar.xz"
      sha256 "c6c71506dc4e4533058221968f9d6102856076973894285ce69f1f9fadc76240"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-apple-darwin.tar.xz"
      sha256 "6ed5cd34edd6dd243e273b46a61ef2341cdc5d31b8389e1ebde408f4be137bba"
    end
  end

  on_linux do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-aarch64-unknown-linux-gnu.tar.xz"
      sha256 "4d24131908b18552e8dd3ecaa62be9b23bd01154be9de8a8cd543731478df1a4"
    else
      url "https://github.com/DecapodLabs/decapod/releases/download/v#{version}/decapod-x86_64-unknown-linux-gnu.tar.xz"
      sha256 "a5161ca10533521d423a72fd1c46abdb77337d203518ee464cecf087cd6eedff"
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
