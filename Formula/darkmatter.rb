# Copyright (c) DecapodLabs. All rights reserved. Proprietary and confidential.
# Official Homebrew formula for Darkmatter (unified local product bundling verified
# Pincher, Amnion, and Decapod runtimes).

class Darkmatter < Formula
  desc "Spatial Computational Intelligence Workspace with bundled engineering tools"
  homepage "https://decapodlabs.ai"
  version "5.0.0"
  license :cannot_represent

  on_macos do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/darkmatter-releases/releases/download/v#{version}/darkmatter_#{version}_darwin_arm64.tar.gz"
      sha256 "8c295439fd32ef8b08361855bac0035adf735196865a1b3e11d1149665dbb238"
    else
      odie "Darkmatter v#{version} darwin/amd64 prebuilt archive is not yet published."
    end
  end

  on_linux do
    odie "Darkmatter v#{version} Linux prebuilt archives are not yet published."
  end

  depends_on macos: :sonoma

  def install
    bin.install "darkmatter"
    libexec.install "Darkmatter.app"
    doc.install "THIRD_PARTY_NOTICES.md"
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
    assert_predicate doc/"THIRD_PARTY_NOTICES.md", :file?
  end
end
