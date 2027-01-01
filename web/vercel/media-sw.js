/* Devon web — media streaming worker (proxy mode).
 *
 * A media element issues its own Range requests and cannot carry an
 * Authorization header, so without this worker the UI must download
 * the whole file as a blob before anything plays. This worker holds
 * the owner token in worker memory only (posted by app.js, never
 * persisted, never in a URL), adds it as a header to same-origin
 * /api/console/media requests, and forwards them untouched — Range
 * included — so audio/video stream progressively and seek natively
 * through the bridge. Every other request passes through untouched.
 */
"use strict";

var ownerToken = "";

self.addEventListener("install", function () {
  self.skipWaiting();
});

self.addEventListener("activate", function (event) {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("message", function (event) {
  var data = event.data || {};
  if (data.type === "devon-media-token") {
    ownerToken = String(data.token || "");
  }
});

self.addEventListener("fetch", function (event) {
  var url = new URL(event.request.url);
  if (url.origin !== self.location.origin ||
      url.pathname !== "/api/console/media") {
    return;
  }
  var headers = new Headers(event.request.headers);
  if (ownerToken) headers.set("Authorization", "Bearer " + ownerToken);
  event.respondWith(
    fetch(new Request(event.request, { headers: headers })));
});
