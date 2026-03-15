import React from "react";
import ReactDOM from "react-dom/client";
import "./index.css";
import { App } from "./App";

// FIX: guard against missing #root element to give a clear error in dev
const rootElement = document.getElementById("root");
if (!rootElement) {
  throw new Error(
    '[main.jsx] Could not find <div id="root"> in index.html. ' +
    "Check that index.html contains <div id=\"root\"></div>."
  );
}

ReactDOM.createRoot(rootElement).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);