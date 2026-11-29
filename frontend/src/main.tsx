import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { perfilChecker } from "./auth/perfil";
import { AuthProvider } from "./auth/AuthProvider";
import { useAuth } from "./auth/AuthContext";
import { AppShell } from "./components/payment/AppShell";
import { DemoAccess } from "./pages/DemoAccess";
import { Aprovacoes } from "./pages/Aprovacoes";
import { PaymentJourney } from "./pages/PaymentJourney";
import { InvoiceHistory } from "./pages/InvoiceHistory";
import { BoasVindas } from "./pages/BoasVindas";
import "./styles.css";
import "./visual.css";
import { Relatorios } from "./pages/Relatorios";
import { RelatoriosFinanceiros } from "./pages/RelatoriosFinanceiros";
import { RelatoriosConsumo } from "./pages/RelatoriosConsumo";
function App() {
  const { session, loading } = useAuth();
  if (loading) return <p role="status">Conferindo sessão…</p>;
  return (
    <BrowserRouter>
      <Routes>
        <Route
          path="/"
          element={session ? <Navigate to="/inicio" replace /> : <DemoAccess />}
        />
        <Route element={session ? <AppShell /> : <Navigate to="/" replace />}>
          <Route path="inicio" element={<BoasVindas />} />
          <Route path="pagamentos" element={perfilChecker(session?.usuario.funcao) ? <Navigate to="/inicio" replace /> : <PaymentJourney />} />
          <Route path="aprovacoes" element={perfilChecker(session?.usuario.funcao) ? <Aprovacoes /> : <Navigate to="/inicio" replace />} />
          <Route path="faturas" element={<InvoiceHistory />} />
          <Route path="relatorios" element={<Relatorios />} />
          <Route path="relatorios/financeiros" element={<RelatoriosFinanceiros />} />
          <Route path="relatorios/consumo" element={<RelatoriosConsumo />} />
        </Route>
        <Route
          path="*"
          element={<Navigate to={session ? "/inicio" : "/"} replace />}
        />
      </Routes>
    </BrowserRouter>
  );
}
ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <AuthProvider><App /></AuthProvider>
  </React.StrictMode>,
);
