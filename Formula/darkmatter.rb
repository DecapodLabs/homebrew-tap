# Copyright (c) DecapodLabs. All rights reserved. Proprietary and confidential.
# Official Homebrew formula for Darkmatter (unified local product bundling verified
# Pincher, Amnion, and Decapod runtimes).

class Darkmatter < Formula
  desc "Unified architectural observability and governed agentic engineering experience"
  homepage "https://decapodlabs.ai"
  version "3.2.0"
  license :cannot_represent

  on_macos do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/darkmatter-releases/releases/download/v#{version}/darkmatter_#{version}_darwin_arm64.tar.gz"
      sha256 "e4b6c012be63fe4dca34b8bf9d94c0176552fb2e733e059c2fa3f51b08f7ee19"
    else
      odie "Darkmatter v#{version} darwin/amd64 prebuilt archive is pending coordinated CI build (private-repo Actions billing limit)."
    end
  end

  on_linux do
    odie "Darkmatter v#{version} Linux prebuilt archives are pending coordinated CI build (private-repo Actions billing limit)."
  end

  def install
    bin.install "darkmatter"
    doc.install "THIRD_PARTY_NOTICES.md" if File.exist?("THIRD_PARTY_NOTICES.md")
  end

  def caveats
    <<~EOS
      Darkmatter ships with verified, version-pinned Pincher, Amnion, and Decapod
      components built into its distribution. No separate installation is required.

      Launch the unified local experience:
        darkmatter

      Or launch the bundled Amnion terminal client:
        darkmatter amnion --repo /path/to/repo

      Inspect verified component provenance:
        darkmatter components
    EOS
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/darkmatter --version")
    components = shell_output("#{bin}/darkmatter components --json")
    assert_match "darkmatter.bundle.v1", components
    assert_match "\"verified\": true", components
  end
end
