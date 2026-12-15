// eslint's settings for the app's JavaScript, kept beside the tools so that its imports
// resolve: eslint's recommended rules, in the browser, with what Frappe's desk provides.
import js from "@eslint/js";
import globals from "globals";

export default [
	js.configs.recommended,
	{
		files: ["**/*.js"],
		languageOptions: {
			ecmaVersion: 2022,
			// Frappe loads the forms' scripts as scripts, not modules.
			sourceType: "script",
			globals: {
				...globals.browser,
				frappe: "readonly",
				__: "readonly",
				$: "readonly",
				erpnext: "readonly",
				// The app's namespace, which box.js fills for the forms' scripts.
				haflinger_saddle: "readonly",
			},
		},
	},
];
