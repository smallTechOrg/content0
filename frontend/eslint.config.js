import js from "@eslint/js";
import react from "eslint-plugin-react";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

const NO_DIALOG = "Blocking browser dialogs are forbidden: use ConfirmDialog or a toast (spec/ui.md).";

export default tseslint.config(
  { ignores: ["dist", "node_modules"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["**/*.{ts,tsx}"],
    languageOptions: { ecmaVersion: 2022, globals: globals.browser },
    plugins: { react, "react-hooks": reactHooks },
    settings: { react: { version: "detect" } },
    rules: {
      ...reactHooks.configs.recommended.rules,
      // All model and user text is data: it is rendered as text nodes, never as HTML.
      "react/no-danger": "error",
      "react/no-danger-with-children": "error",
      "react/jsx-no-script-url": "error",
      "react/jsx-no-target-blank": "error",
      "react/jsx-key": "error",
      "no-alert": "error",
      "no-restricted-globals": [
        "error",
        { name: "alert", message: NO_DIALOG },
        { name: "confirm", message: NO_DIALOG },
        { name: "prompt", message: NO_DIALOG },
      ],
      "no-restricted-properties": [
        "error",
        { object: "window", property: "alert", message: NO_DIALOG },
        { object: "window", property: "confirm", message: NO_DIALOG },
        { object: "window", property: "prompt", message: NO_DIALOG },
        { property: "innerHTML", message: "Never inject HTML: render text nodes." },
        { property: "outerHTML", message: "Never inject HTML: render text nodes." },
      ],
      "@typescript-eslint/no-unused-vars": ["error", { argsIgnorePattern: "^_", varsIgnorePattern: "^_" }],
      "@typescript-eslint/consistent-type-imports": "error",
    },
  },
  {
    files: ["vite.config.ts", "eslint.config.js"],
    languageOptions: { globals: globals.node },
  },
);
