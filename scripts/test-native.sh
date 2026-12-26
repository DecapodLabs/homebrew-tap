#!/usr/bin/env bash
# Run inside a disposable, fully fetched DecapodLabs tap.
set -euo pipefail
export HOMEBREW_NO_AUTO_UPDATE=1

test "$(pwd -P)" = "$(cd "$(brew --repository DecapodLabs/tap)" && pwd -P)"
test "$(git rev-parse --is-shallow-repository)" = false
git diff --quiet HEAD -- Formula

for app in decapod memoria; do
  formula="DecapodLabs/tap/$app"
  file="Formula/$app.rb"
  brew install "$formula"
  test "$(command -v "$app")" = "$(brew --prefix)/bin/$app"
  if [ "$app" = "decapod" ]; then
    test "$(command -v memoria)" = "$(brew --prefix)/bin/memoria"
  fi
  brew test "$formula"
  brew uninstall --force "$formula"
  test ! -e "$(brew --prefix)/bin/$app"
  if [ "$app" = "decapod" ]; then
    if brew list --formula "DecapodLabs/tap/memoria" >/dev/null 2>&1; then
      brew uninstall --force "DecapodLabs/tap/memoria"
    fi
    test ! -e "$(brew --prefix)/bin/memoria"
  fi

  # Ignore changes to tests, descriptions and checksums at the same version.
  bump=$(git log -1 --format=%H -G '^  version "' -- "$file")
  test -n "$bump"
  if ! git cat-file -e "$bump^:$file" 2>/dev/null; then
    echo "$app has only its first stable version"
    continue
  fi
  (
    trap 'git restore --source=HEAD -- "$file"' EXIT
    git show "$bump^:$file" > "$file"
    brew install "$formula"
    brew test "$formula"
  )
  brew upgrade "$formula"
  if [ "$app" = "decapod" ]; then
    test "$(command -v memoria)" = "$(brew --prefix)/bin/memoria"
  fi
  brew test "$formula"
  brew uninstall --force "$formula"
  test ! -e "$(brew --prefix)/bin/$app"
  if [ "$app" = "decapod" ]; then
    if brew list --formula "DecapodLabs/tap/memoria" >/dev/null 2>&1; then
      brew uninstall --force "DecapodLabs/tap/memoria"
    fi
    test ! -e "$(brew --prefix)/bin/memoria"
  fi
done
