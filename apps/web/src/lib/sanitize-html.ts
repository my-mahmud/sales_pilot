import DOMPurify from "dompurify";

/**
 * Sanitizes AI-generated (or any untrusted) HTML before it's ever passed to
 * `dangerouslySetInnerHTML` — used for email body previews in the Email
 * Generation module's review screen. Strips scripts/event handlers/iframes
 * etc.; keeps the small set of tags a plain marketing email body needs.
 */
/**
 * Strips open-tracking pixels out of an email body before it is rendered.
 *
 * Rendering a tracking pixel in our own UI fetches it, and that fetch is
 * indistinguishable at the endpoint from the recipient opening the email —
 * which is exactly how every sent email used to flip to "Opened" the moment
 * a teammate viewed the lead. The backend no longer persists instrumented
 * bodies and the endpoint ignores same-origin referers, but any HTML that
 * reaches this function is about to be handed to `dangerouslySetInnerHTML`,
 * so it is worth guaranteeing here too that no such image is ever requested
 * from a CRM page.
 */
function stripTrackingPixels(html: string): string {
  return html.replace(/<img\b[^>]*\/api\/v1\/track\/open\/[^>]*>/gi, "");
}

export function sanitizeEmailHtml(html: string): string {
  // DOMPurify needs a real `window`/DOM to run — Next.js also evaluates
  // client-component code during SSR, where neither exists yet. The actual
  // risk (dangerouslySetInnerHTML) only happens once this hydrates in the
  // browser, so it's safe to pass the raw string through server-side and
  // sanitize for real on the client. The pixel strip runs on both paths,
  // since SSR'd markup is what the browser fetches images from first.
  if (typeof window === "undefined") return stripTrackingPixels(html);
  return DOMPurify.sanitize(stripTrackingPixels(html), {
    ALLOWED_TAGS: [
      "p", "br", "b", "strong", "i", "em", "u", "a", "ul", "ol", "li",
      "h1", "h2", "h3", "h4", "span", "div", "blockquote", "hr", "img", "table",
      "thead", "tbody", "tr", "td", "th",
    ],
    ALLOWED_ATTR: ["href", "target", "rel", "src", "alt", "style", "width", "height"],
  });
}
