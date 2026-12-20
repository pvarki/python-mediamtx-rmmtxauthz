// The guide links in the translations name the public docs site. A deployment
// that cannot reach it sets another address, which App reads at start.
const PUBLIC_DOCS = "https://docs.opendefence.fi";
let docsBaseUrl = PUBLIC_DOCS;

export function setDocsBaseUrl(url: string) {
  docsBaseUrl = url.replace(/\/$/, "");
}

export function docsUrl(url: string) {
  return url.startsWith(PUBLIC_DOCS)
    ? docsBaseUrl + url.slice(PUBLIC_DOCS.length)
    : url;
}
