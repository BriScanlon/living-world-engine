import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./index.css";
import "./looks.css";
import { applyLook } from "./looks";

applyLook();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
