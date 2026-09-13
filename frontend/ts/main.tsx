/* eslint-disable @typescript-eslint/no-unsafe-member-access */
/* eslint-disable @typescript-eslint/no-unsafe-return */
/* eslint-disable @typescript-eslint/no-unsafe-assignment */
/* eslint-disable @typescript-eslint/no-floating-promises */
/* eslint-disable @typescript-eslint/no-explicit-any */
// import axios from "@/lib/axios";

import { createRoot } from "react-dom/client";
import { createInertiaApp } from "@inertiajs/react";
import { Toaster } from "@/components/ui/toast";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "./main.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
    },
  },
});

// IMPORTANT : récupérer les pages UNIQUEMENT dans ./pages/
// pour éviter les erreurs de glob sur des dossiers inexistants
const pages = import.meta.glob("./pages/**/*.tsx");

document.addEventListener("DOMContentLoaded", () => {
  // axios.defaults.xsrfCookieName = "csrftoken";
  // axios.defaults.xsrfHeaderName = "X-CSRFToken";

  // Récupération explicite des données de la page
  const appElement = document.getElementById("app");
  if (!appElement) {
    throw new Error("L'élément #app est introuvable.");
  }

  let initialPage;
  try {
    initialPage = JSON.parse(appElement.dataset.page || "{}");
  } catch (e) {
    console.error("Erreur de parsing data-page :", e);
    initialPage = {};
  }

  createInertiaApp({
    // On fournit explicitement les données initiales
    page: initialPage,
    resolve: async (name) => {
      // On ne cherche que dans ./pages/ (pas de plugins ni apps)
      const path = `./pages/${name}.tsx`;
      const importer = pages[path] as
        | (() => Promise<{ default: any }>)
        | undefined;
      if (!importer) {
        throw new Error(`Page not found: ${name}`);
      }
      const page = (await importer()).default;
      return page;
    },
    setup({ el, App, props }) {
      createRoot(el).render(
        <QueryClientProvider client={queryClient}>
          <App {...props} />
          <Toaster />
        </QueryClientProvider>,
      );
    },
  });
});
