import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    include: ["src/**/*.test.{ts,tsx}"],
    css: true,
    globals: true,
    // Node 25+ ships its own Web Storage, which shadows jsdom's localStorage
    // with an undefined global unless a backing file is given. Use jsdom's.
    execArgv: ["--no-experimental-webstorage"],
  },
});
