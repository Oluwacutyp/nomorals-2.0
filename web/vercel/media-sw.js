/* Devon web — media streaming + offline shell worker.
 *
 * A media element issues its own Range requests and cannot carry an
 * Authorization header, so without this worker the UI must download
 * the whole file as a blob before anything plays. This worker holds
 * the owner token in worker memory only (posted by app.js, never
 * persisted, never in a URL), adds it as a header to same-origin
 * /api/console/media requests, and forwards them untouched — Range
 * included — so audio/video stream progressively and seek natively
 * through the bridge. It also caches the secret-free app shell so
 * the installed app opens offline; every other request passes
 * through untouched.
 */
"use strict";

var ownerToken = "";

/* Offline app shell (audit115): the installed app must open with
 * no connection so drafts and the offline outbox stay reachable.
 * Only the secret-free shell paths below are cached, network-first
 * (fresh online, cached offline). API, media, credentialed,
 * cross-origin and non-GET traffic is never intercepted for the
 * cache, and cache keys are bare paths -- share-in words or any
 * other query never ride a key. */
var SHELL_CACHE = "devon-shell-v1";
var SHELL_PATHS = ["/", "/index.html", "/app.js", "/styles.css",
  "/manifest.webmanifest", "/icon-192.png", "/icon-512.png"];
var SHELL_HOME = "/";

function shellKey(url) {
  return url.origin + url.pathname;
}

function precacheShell() {
  return caches.open(SHELL_CACHE).then(function (cache) {
    return Promise.all(SHELL_PATHS.map(function (path) {
      return fetch(path).then(function (resp) {
        if (resp && resp.ok) {
          return cache.put(self.location.origin + path,
                           resp.clone());
        }
      }).catch(function () {});
    }));
  }).catch(function () {});
}

function pruneShellCaches() {
  return caches.keys().then(function (names) {
    return Promise.all(names.map(function (name) {
      if (name.indexOf("devon-shell-") === 0 &&
          name !== SHELL_CACHE) {
        return caches.delete(name);
      }
    }));
  }).catch(function () {});
}

function serveShell(event, url) {
  var key = shellKey(url);
  event.respondWith(
    fetch(event.request).then(function (resp) {
      if (resp && resp.ok) {
        var copy = resp.clone();
        caches.open(SHELL_CACHE).then(function (cache) {
          return cache.put(key, copy);
        }).catch(function () {});
      }
      return resp;
    }).catch(function () {
      return caches.open(SHELL_CACHE).then(function (cache) {
        return cache.match(key).then(function (hit) {
          if (hit) return hit;
          if (event.request.mode === "navigate") {
            return cache.match(
              self.location.origin + SHELL_HOME);
          }
          return undefined;
        });
      }).then(function (hit) {
        return hit || new Response(
          "Devon is offline and this part is not cached yet.",
          { status: 503,
            headers: { "Content-Type": "text/plain" } });
      });
    }));
}

self.addEventListener("install", function (event) {
  self.skipWaiting();
  event.waitUntil(precacheShell());
});

self.addEventListener("activate", function (event) {
  event.waitUntil(
    Promise.all([self.clients.claim(), pruneShellCaches()]));
});

/* Unread notification click (audit124): the notification
 * is shown through this registration because the
 * constructor is illegal on phones. Focus an existing
 * Devon window and tell it to jump to the new messages;
 * open the carried bare path only when none exists. */
self.addEventListener("notificationclick", function (event) {
  event.notification.close();
  var data = event.notification.data || {};
  var path = (typeof data.path === "string" &&
      data.path.charAt(0) === "/" &&
      data.path.charAt(1) !== "/" &&
      data.path.indexOf("?") === -1)
    ? data.path : SHELL_HOME;
  event.waitUntil(
    clients.matchAll({type: "window",
        includeUncontrolled: true})
      .then(function (list) {
        for (var i = 0; i < list.length; i++) {
          var client = list[i];
          if (client.url &&
              client.url.indexOf(
                self.location.origin) === 0 &&
              "focus" in client) {
            client.postMessage(
              {type: "devon-notification-open"});
            return client.focus();
          }
        }
        return clients.openWindow(path);
      }));
});

self.addEventListener("message", function (event) {
  var data = event.data || {};
  if (data.type === "devon-media-token") {
    ownerToken = String(data.token || "");
  }
});

self.addEventListener("fetch", function (event) {
  var url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname === "/api/console/media") {
    var headers = new Headers(event.request.headers);
    if (ownerToken) {
      headers.set("Authorization", "Bearer " + ownerToken);
    }
    event.respondWith(
      fetch(new Request(event.request, { headers: headers })));
    return;
  }
  if (event.request.method !== "GET" ||
      SHELL_PATHS.indexOf(url.pathname) === -1 ||
      event.request.headers.get("Authorization") ||
      event.request.headers.get("X-Console-Token")) {
    return;
  }
  serveShell(event, url);
});
