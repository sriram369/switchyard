import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  {
    // Text that people read has curly quotes. Code samples keep the straight ones.
    files: ["app/**/*.tsx", "components/**/*.tsx"],
    ignores: ["components/ui/**"],
    rules: {
      "no-restricted-syntax": [
        "error",
        ...["JSXText[raw=/&(quot|apos);/]", "Literal[value=/[a-z]'[a-z]/]", "TemplateElement[value.raw=/[a-z]'[a-z]/]"].map(
          (selector) => ({ selector, message: "Use curly quotes in visible text: \u201c \u201d \u2019" }),
        ),
      ],
    },
  },
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
  ]),
]);

export default eslintConfig;
