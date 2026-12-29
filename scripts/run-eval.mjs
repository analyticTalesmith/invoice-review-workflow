import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const promptfoo = fileURLToPath(new URL("../node_modules/promptfoo/dist/src/entrypoint.js", import.meta.url));
const result = spawnSync(
  process.execPath,
  [promptfoo, "eval", "--config", "evals/promptfooconfig.yaml"],
  {
    stdio: "inherit",
    env: {
      ...process.env,
      PROMPTFOO_DISABLE_TELEMETRY: "1",
      PROMPTFOO_DISABLE_UPDATE: "1",
    },
  },
);

process.exit(result.status ?? 1);
