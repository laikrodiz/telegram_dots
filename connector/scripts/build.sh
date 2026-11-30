#!/usr/bin/env bash
set -euo pipefail

project_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
dist_root="$project_root/dist"

rm -rf "$dist_root"
mkdir -p "$dist_root/server" "$dist_root/.openai"
# Bundle the local ESM companion without installing a build dependency.
{ cat "$project_root/worker/relay.js" | sed -E 's/^export async function/async function/'; tail -n +2 "$project_root/worker/index.js"; } > "$dist_root/server/index.js" 
cp "$project_root/.openai/hosting.json" "$dist_root/.openai/hosting.json"

echo "Built $dist_root"
