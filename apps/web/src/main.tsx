import { createRoot } from "react-dom/client";
import { App } from "./features/workspace/App";
import "./style.css";
import "./workspace-theme.css";

createRoot(document.getElementById("root")!).render(<App/>);
