import { Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import AskPage from "./pages/AskPage";
import SchemaPage from "./pages/SchemaPage";
import AuditPage from "./pages/AuditPage";
import EvaluationPage from "./pages/EvaluationPage";
import SavedPage from "./pages/SavedPage";

export default function App() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<AskPage />} />
        <Route path="/schema" element={<SchemaPage />} />
        <Route path="/audit" element={<AuditPage />} />
        <Route path="/evaluation" element={<EvaluationPage />} />
        <Route path="/saved" element={<SavedPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Layout>
  );
}
