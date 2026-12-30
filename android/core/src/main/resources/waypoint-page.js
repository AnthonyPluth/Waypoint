(function () {
  var report = function (status, url) {
    if (status !== 401) { return; }
    var path;
    try {
      var parsed = new URL(url, location.href);
      if (parsed.origin !== location.origin) { return; }
      path = parsed.pathname;
    } catch (e) { return; }
    window.waypointAndroid.postMessage(JSON.stringify({ type: "unauthorized", status: status, path: path }));
  };
  var nativeFetch = window.fetch;
  window.fetch = function () {
    var args = arguments;
    return nativeFetch.apply(this, args).then(function (response) {
      report(response.status, response.url);
      return response;
    });
  };
  var nativeSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function () {
    this.addEventListener("loadend", function () { report(this.status, this.responseURL); });
    return nativeSend.apply(this, arguments);
  };
})();
