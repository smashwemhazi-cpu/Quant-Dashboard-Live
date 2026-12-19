#!/usr/bin/env bash
# Compile every cBot in this folder against the official cTrader.Automate package, one project
# per bot (cTrader allows a single algo per assembly). Needs the .NET SDK (6 or later).
#   bash bots/ctrader/check_build.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
VERSION="${CTRADER_AUTOMATE_VERSION:-1.0.21}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
status=0
for src in "$HERE"/*.cs; do
  name="$(basename "$src" .cs)"
  mkdir -p "$WORK/$name"
  cat > "$WORK/$name/$name.csproj" <<PROJ
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net6.0</TargetFramework>
    <EnableDefaultCompileItems>false</EnableDefaultCompileItems>
  </PropertyGroup>
  <ItemGroup><PackageReference Include="cTrader.Automate" Version="$VERSION" /></ItemGroup>
  <ItemGroup><Compile Include="$src" /></ItemGroup>
</Project>
PROJ
  if dotnet build "$WORK/$name/$name.csproj" -nologo -v q -warnaserror > "$WORK/$name.log" 2>&1; then
    echo "OK    $name"
  else
    echo "FAIL  $name"; grep -E "error|warning" "$WORK/$name.log" | sort -u; status=1
  fi
done
exit $status
