import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "path";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  build: {
    rollupOptions: {
      output: {
        // Split heavy libs into their own chunks so the login + welcome
        // pages don't have to download react-pdf and pdfjs upfront.
        // Saves ~500 KB on first-page-load until the user actually hits
        // a PDF-rendering page (form/upload/review/confirmation).
        manualChunks: {
          "react-vendor": ["react", "react-dom", "react-router-dom"],
          "pdf-vendor": ["react-pdf", "pdfjs-dist"],
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "https://func-vaform-dev.azurewebsites.net",
        changeOrigin: true,
      },
    },
  },
});
