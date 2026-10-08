import eslint from "@eslint/js"
import reactHooks from "eslint-plugin-react-hooks"
import globals from "globals"
import tseslint from "typescript-eslint"

export default tseslint.config(
  {
    ignores: ["dist/", "src/routeTree.gen.ts"],
  },
  eslint.configs.recommended,
  {
    files: ["**/*.{ts,tsx}"],
    extends: [tseslint.configs.strictTypeChecked],
    languageOptions: {
      globals: globals.browser,
      parserOptions: {
        projectService: true,
      },
    },
    plugins: {
      "react-hooks": reactHooks,
    },
    rules: {
      ...reactHooks.configs.recommended.rules,
      "no-restricted-syntax": [
        "error",
        {
          selector: "Literal[value=/—/], JSXText[value=/—/], TemplateElement[value.raw=/—/]",
          message: "No em dashes in copy",
        },
      ],
    },
  },
  {
    // Timestamps render through lib/tenantTime.ts presets in the tenant timezone (#616).
    files: ["src/components/**/*.tsx", "src/routes/**/*.tsx"],
    ignores: ["**/*.test.tsx"],
    rules: {
      "no-restricted-syntax": [
        "error",
        {
          selector: "Literal[value=/—/], JSXText[value=/—/], TemplateElement[value.raw=/—/]",
          message: "No em dashes in copy",
        },
        {
          selector: "CallExpression[callee.property.name='toISOString']",
          message: "Format dates with formatTenantDateTime/formatTenantDay from @/lib/tenantTime",
        },
        {
          selector:
            "CallExpression[callee.property.name='slice'][arguments.0.value=0]:matches([arguments.1.value=7], [arguments.1.value=10], [arguments.1.value=16], [arguments.1.value=19])",
          message: "Do not slice timestamps; use formatTenantDateTime/formatTenantDay from @/lib/tenantTime",
        },
      ],
    },
  },
)
