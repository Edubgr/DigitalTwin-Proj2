const browserGlobals = Object.fromEntries(
  [
    "document",
    "window",
    "performance",
    "fetch",
    "WebSocket",
    "Chart",
    "requestAnimationFrame",
    "console",
    "setTimeout",
    "clearTimeout",
  ].map((name) => [name, "readonly"]),
);

export default [
  {
    files: ["**/static/js/viewer/**/*.js", "**/static/js/gripper.js"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      globals: browserGlobals,
    },
    rules: { "no-undef": "error", "no-unused-vars": "error" },
  },
];
