import { apiRequest } from "./api";

export function fetchReviews(signal) {
  return apiRequest("/feedback/reviews", { signal });
}

export function submitReview(payload) {
  return apiRequest("/feedback/reviews", {
    method: "POST",
    body: payload,
  });
}

export async function submitBugReport(payload) {
  const result = await apiRequest("/feedback/bugs", {
    method: "POST",
    body: payload,
  });

  if (result?.web3forms_key) {
    try {
      const formPayload = {
        access_key: result.web3forms_key,
        subject: `[FaceAuto Bug Report #${result.id}] ${payload.type || "other"}`,
        from_name: "FaceAuto Bug Reporter",
        category: payload.type || "other",
        page_url: payload.page_url || "",
        message: [
          `Report ID: #${result.id}`,
          `Category: ${payload.type || "other"}`,
          `Reporter Email: ${payload.email || "Not provided"}`,
          `Page URL: ${payload.page_url || "Not provided"}`,
          "",
          "Description:",
          payload.description,
        ].join("\n"),
      };
      if (payload.email) {
        formPayload.replyto = payload.email;
      }

      await fetch("https://api.web3forms.com/submit", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify(formPayload),
      });
    } catch {
      // Bug report is already safely persisted in the backend database
    }
  }

  return result;
}
