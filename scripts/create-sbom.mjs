import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const result = spawnSync(
  process.execPath,
  [
    fileURLToPath(
      new URL("../node_modules/@cyclonedx/cyclonedx-npm/bin/cyclonedx-npm-cli.js", import.meta.url),
    ),
    "--package-lock-only",
    "--output-file",
    "sbom-evals.cdx.json",
  ],
  { stdio: "inherit" },
);
process.exit(result.status ?? 1);
