class Darkmatter < Formula
  desc "Spatial Computational Intelligence Workspace with bundled engineering tools"
  homepage "https://github.com/DecapodLabs/darkmatter"
  version "5.2.10"
  license "MIT"

  url "https://github.com/DecapodLabs/darkmatter-releases/releases/download/v#{version}/darkmatter_#{version}_darwin_arm64.tar.gz"
  sha256 "c27ad169948874492c64a0442eda0ec16d2efd8f45fa75b916c4fbbfec0e04d3"

  depends_on arch: :arm64
  depends_on macos: :sonoma

  def install
    bin.install "darkmatter"
    libexec.install "Darkmatter.app"
    doc.install "THIRD_PARTY_NOTICES.md", "LICENSE"
  end

  def caveats
    <<~EOS
      Launch the native Darkmatter desktop workspace:
        darkmatter

      Or open the native app directly:
        open #{opt_libexec}/Darkmatter.app

      Launch the bundled Amnion terminal client:
        darkmatter amnion --repo /path/to/repo

      Inspect the verified Pincher, Amnion, and Decapod runtimes:
        darkmatter components
    EOS
  end

  test do
    require "json"

    assert_match version.to_s, shell_output("#{bin}/darkmatter --version")
    manifest = JSON.parse(shell_output("#{bin}/darkmatter components --json"))
    assert_equal "darkmatter.bundle.v1", manifest.fetch("schema_version")
    assert_equal version.to_s, manifest.fetch("darkmatter_version")
    assert_equal true, manifest.fetch("bundled")
    assert_equal "darwin", manifest.fetch("target_os")
    assert_equal "arm64", manifest.fetch("target_arch")
    %w[pincher amnion decapod].each do |name|
      component = manifest.fetch("components").fetch(name)
      assert_equal true, component.fetch("available"), "#{name} availability"
      assert_equal true, component.fetch("verified"), "#{name} integrity"
    end
    assert_predicate libexec/"Darkmatter.app/Contents/MacOS/DarkmatterDesktop", :executable?
    assert_predicate doc/"LICENSE", :file?
    assert_predicate doc/"THIRD_PARTY_NOTICES.md", :file?
  end
end
