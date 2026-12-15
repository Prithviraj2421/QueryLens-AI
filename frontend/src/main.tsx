import React from "react";
import ReactDOM from "react-dom/client";
import { HashRouter } from "react-router-dom";
import App from "./App";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    {/* Hash routing keeps deep links working when FastAPI serves the static build at "/". */}
    <HashRouter>
      <App />
    </HashRouter>
  </React.StrictMode>,
);
