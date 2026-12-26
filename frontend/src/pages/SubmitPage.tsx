import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError } from "../api/client";
import { createSubmission, type InputType } from "../api/endpoints";
import { ErrorState } from "../components/ErrorState";

const MAX_CLIENT_BYTES = 10 * 1024 * 1024; // UX hint only; server enforces limits
const PDF_ACCEPT = ".pdf,application/pdf";
const IMAGE_ACCEPT = ".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp";

const TABS: ReadonlyArray<{ type: InputType; label: string; hint: string }> = [
  {
    type: "text",
    label: "Text",
    hint: "Paste the announcement, email, or WhatsApp/Telegram message text.",
  },
  {
    type: "url",
    label: "URL",
    hint: "Enter a public http:// or https:// announcement URL.",
  },
  {
    type: "pdf",
    label: "PDF",
    hint: "Upload an opportunity flyer or brochure PDF (up to 10 MB).",
  },
  {
    type: "image",
    label: "Image",
    hint: "Upload a screenshot or poster image (PNG, JPEG, or WebP, up to 10 MB).",
  },
];

export function SubmitPage() {
  const navigate = useNavigate();
  const [inputType, setInputType] = useState<InputType>("text");
  const [text, setText] = useState("");
  const [url, setUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<{
    title: string;
    message: string;
    code?: string;
    requestId?: string | null;
  } | null>(null);

  const switchTab = (next: InputType) => {
    setInputType(next);
    setFile(null);
    setError(null);
  };

  const validateClient = (): string | null => {
    if (inputType === "text") {
      if (!text.trim()) return "Please paste the opportunity announcement text.";
    } else if (inputType === "url") {
      const trimmed = url.trim();
      if (!trimmed) return "Please enter an announcement URL.";
      try {
        const parsed = new URL(trimmed);
        if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
          return "Only http:// and https:// URLs are supported.";
        }
      } catch {
        return "Please enter a valid URL starting with http:// or https://.";
      }
    } else if (inputType === "pdf") {
      if (!file) return "Please select a PDF file to upload.";
      if (file.size === 0) return "The selected file is empty.";
      if (file.size > MAX_CLIENT_BYTES) return "PDF exceeds the 10 MB upload limit.";
      const isPdf =
        file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
      if (!isPdf) return "Please upload a valid .pdf file.";
    } else if (inputType === "image") {
      if (!file) return "Please select an image file to upload.";
      if (file.size === 0) return "The selected file is empty.";
      if (file.size > MAX_CLIENT_BYTES) return "Image exceeds the 10 MB upload limit.";
      const lower = file.name.toLowerCase();
      const okType =
        ["image/png", "image/jpeg", "image/webp"].includes(file.type) ||
        lower.endsWith(".png") ||
        lower.endsWith(".jpg") ||
        lower.endsWith(".jpeg") ||
        lower.endsWith(".webp");
      if (!okType) return "Please upload a PNG, JPEG, or WebP image.";
    }
    return null;
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);

    const validationMessage = validateClient();
    if (validationMessage) {
      setError({ title: "Check your submission", message: validationMessage });
      return;
    }

    setIsSubmitting(true);
    try {
      const created = await createSubmission({
        inputType,
        text: inputType === "text" ? text.trim() : undefined,
        url: inputType === "url" ? url.trim() : undefined,
        file: inputType === "pdf" || inputType === "image" ? file ?? undefined : undefined,
      });
      navigate(`/submissions/${encodeURIComponent(created.submission_id)}`);
    } catch (err) {
      if (err instanceof ApiError) {
        setError({
          title: "Submission rejected",
          message: err.message,
          code: err.code,
          requestId: err.requestId,
        });
      } else {
        setError({
          title: "Submission failed",
          message:
            err instanceof Error ? err.message : "An unexpected error occurred.",
        });
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const activeTab = TABS.find((t) => t.type === inputType)!;

  return (
    <div className="space-y-6">
      <section>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
          Verify an Opportunity
        </h1>
        <p className="mt-1.5 max-w-2xl text-sm leading-relaxed text-slate-600">
          Submit an internship, hackathon, scholarship, or student program announcement.
          TrustTrace extracts individual claims, looks for independent evidence, flags
          inconsistencies, and shows clearly what remains unknown.
        </p>
      </section>

      <form
        onSubmit={handleSubmit}
        noValidate
        className="rounded-lg border border-slate-200 bg-white p-5 shadow-xs sm:p-6"
      >
        <div
          role="tablist"
          aria-label="Submission input type"
          className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-3"
        >
          {TABS.map((tab) => (
            <button
              key={tab.type}
              role="tab"
              type="button"
              aria-selected={inputType === tab.type}
              onClick={() => switchTab(tab.type)}
              className={`rounded-md px-3.5 py-1.5 text-sm font-medium transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-600 ${
                inputType === tab.type
                  ? "bg-slate-900 text-white"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <p className="mt-4 text-xs text-slate-600">{activeTab.hint}</p>

        <div className="mt-3">
          {inputType === "text" && (
            <label htmlFor="announcement-text" className="block">
              <span className="sr-only">Announcement text</span>
              <textarea
                id="announcement-text"
                name="text"
                rows={7}
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder={
                  "Organization: ...\nRole: ...\nStipend: ...\nDeadline: YYYY-MM-DD\nApplication URL: https://..."
                }
                disabled={isSubmitting}
                className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none focus:ring-2 focus:ring-sky-600/20 disabled:bg-slate-50"
              />
            </label>
          )}

          {inputType === "url" && (
            <label htmlFor="announcement-url" className="block">
              <span className="sr-only">Announcement URL</span>
              <input
                id="announcement-url"
                name="url"
                type="url"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://example.org/opportunities/internship"
                disabled={isSubmitting}
                className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none focus:ring-2 focus:ring-sky-600/20 disabled:bg-slate-50"
              />
            </label>
          )}

          {(inputType === "pdf" || inputType === "image") && (
            <label
              htmlFor="announcement-file"
              className="block cursor-pointer rounded-lg border-2 border-dashed border-slate-300 bg-slate-50 p-6 text-center transition hover:border-sky-400 hover:bg-sky-50/40"
            >
              <input
                id="announcement-file"
                name="file"
                type="file"
                accept={inputType === "pdf" ? PDF_ACCEPT : IMAGE_ACCEPT}
                disabled={isSubmitting}
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="sr-only"
              />
              <span className="block text-sm font-medium text-slate-800">
                {file
                  ? file.name
                  : inputType === "pdf"
                    ? "Click to choose a PDF file"
                    : "Click to choose a PNG, JPEG, or WebP image"}
              </span>
              <span className="mt-1 block text-xs text-slate-500">
                {file
                  ? `${(file.size / 1024).toFixed(1)} KB selected`
                  : "Maximum 10 MB. Server validates file signature and MIME type."}
              </span>
            </label>
          )}
        </div>

        {error && (
          <div className="mt-4">
            <ErrorState
              title={error.title}
              message={error.message}
              code={error.code}
              requestId={error.requestId}
            />
          </div>
        )}

        <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
          <p className="text-xs text-slate-500">
            Avoid submitting private phone numbers, bank details, or personal IDs.
          </p>
          <button
            type="submit"
            disabled={isSubmitting}
            className="inline-flex items-center gap-2 rounded-md bg-sky-700 px-5 py-2 text-sm font-semibold text-white transition hover:bg-sky-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-700 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {isSubmitting ? "Submitting…" : "Start Verification"}
          </button>
        </div>
      </form>

      <section className="rounded-lg border border-slate-200 bg-white p-4 text-xs text-slate-600">
        <h2 className="font-semibold text-slate-800">What TrustTrace Checks</h2>
        <ul className="mt-2 grid gap-1.5 sm:grid-cols-2">
          <li>• Independent existence of the organization and announcement</li>
          <li>• Stipend, fee, duration, eligibility, and deadline consistency</li>
          <li>• Official domain, redirect, and lookalike/spoof signals</li>
          <li>• Clear separation of verified, contradicted, and unverified claims</li>
        </ul>
      </section>
    </div>
  );
}
