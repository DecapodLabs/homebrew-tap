# Copyright (c) DecapodLabs. All rights reserved. Proprietary and confidential.
# Official Homebrew formula for Darkmatter (unified local product bundling verified
# Pincher, Amnion, and Decapod runtimes).

class Darkmatter < Formula
  desc "Unified architectural observability and governed agentic engineering experience"
  homepage "https://decapodlabs.ai"
  version "4.5.0"
  license :cannot_represent

  on_macos do
    if Hardware::CPU.arm?
      url "https://github.com/DecapodLabs/darkmatter-releases/releases/download/v#{version}/darkmatter_#{version}_darwin_arm64.tar.gz"
      sha256 "da4cc8187697855a588850b27007676337c4ef383432117cf761024c7ef70949"
    else
      odie "Darkmatter v#{version} darwin/amd64 prebuilt archive is not yet published."
    end
  end

  on_linux do
    odie "Darkmatter v#{version} Linux prebuilt archives are not yet published."
  end

  def install
    bin.install "darkmatter"
    libexec.install "Darkmatter.app" if File.exist?("Darkmatter.app")
    doc.install "THIRD_PARTY_NOTICES.md" if File.exist?("THIRD_PARTY_NOTICES.md")
  end

  def caveats
    <<~EOS
      Darkmatter 4.5.0 ships with verified, version-pinned Pincher (0.3.1),
      Amnion (0.3.1), and Decapod (0.184.0) runtimes plus the native macOS
      Darkmatter.app desktop shell with the unified persistent WebGL2 PBR
      Computational Intelligence Superstructure, composable analytical DAGs,
      counterfactual & Pareto design-space exploration, and cross-repo fusion.
      No separate installation is required.

      Launch the unified local experience (native desktop app or browser):
        darkmatter

      Open the native macOS app bundle directly:
        open #{opt_libexec}/Darkmatter.app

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
    assert_predicate libexec/"Darkmatter.app/Contents/MacOS/DarkmatterDesktop", :executable?
  end
end
