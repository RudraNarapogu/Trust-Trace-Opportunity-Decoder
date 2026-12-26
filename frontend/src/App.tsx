import { Link, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { SubmissionPage } from "./pages/SubmissionPage";
import { SubmitPage } from "./pages/SubmitPage";

function NotFoundPage() {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-6 text-center">
      <h1 className="text-lg font-semibold text-slate-900">Page not found</h1>
      <p className="mt-1 text-sm text-slate-600">
        The requested route does not exist in this MVP build.
      </p>
      <Link
        to="/"
        className="mt-4 inline-block rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700"
      >
        Go to New Investigation
      </Link>
    </div>
  );
}

export default function App() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<SubmitPage />} />
        <Route path="/submissions/:submissionId" element={<SubmissionPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </Layout>
  );
}
