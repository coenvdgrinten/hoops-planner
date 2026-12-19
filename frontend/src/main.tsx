import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "./App";

// Dismiss the boot splash (index.html) as soon as the app is ready. The floor
// is tuned to the crest's draw-on animation (~1.4s: rings → seams → stars →
// text) so the splash isn't cut off mid-draw on warm-cache loads. Slow loads
// only extend it further.
const MIN_SPLASH_MS = 1800;
const wait = Math.max(0, MIN_SPLASH_MS - performance.now());
setTimeout(() => document.documentElement.classList.add("js-ready"), wait);

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      retry: 3,
    },
  },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </StrictMode>
);
