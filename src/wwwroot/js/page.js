// Browser facts Blazor has no API for. Nothing here draws the page.
window.resultsPage = Object.assign(window.resultsPage || {}, {
  prefersDark: function () {
    return !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
  },
  // The colour choice index.html applied before the first paint: system | light | dark, and whether the page is dark.
  themeChoice: function () {
    return document.documentElement.getAttribute('data-theme-choice') || 'system';
  },
  themeDark: function () {
    return document.documentElement.getAttribute('data-theme') === 'dark';
  },
  // Apply a choice (and, for light/dark/system alike, the scheme it resolved to). save=true also stores it under bench.theme; a
  // storage that throws is ignored and the choice still applies to the page. Returns whether it was stored.
  setTheme: function (choice, dark, save) {
    window.resultsPage.applyTheme(choice, dark);
    if (!save) return false;
    try { localStorage.setItem('bench.theme', choice); return true; } catch (e) { return false; }
  },
  isHidden: function () {
    return document.hidden;
  },
  // Tell the page when the tab is looked at again, so it can re-read stale data straight away.
  watchVisible: function (page) {
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) page.invokeMethodAsync('OnTabVisible');
    });
  },
  // Copy text to the clipboard (the async Clipboard API only; a denial or an unavailable API is reported, never faked).
  copyText: async function (text) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) { await navigator.clipboard.writeText(text); return true; }
    } catch (e) { }
    return false;
  },
  // Save a text file from memory: the CSV carries a UTF-8 BOM so spreadsheets read the dashes and separators correctly.
  downloadFile: function (name, content) {
    var blob = new Blob([name.toLowerCase().endsWith('.csv') ? '\uFEFF' + content : content], { type: 'text/plain;charset=utf-8' });
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url; a.download = name;
    document.body.appendChild(a); a.click();
    requestAnimationFrame(function () { document.body.removeChild(a); URL.revokeObjectURL(url); });
  },
  back: function () {
    history.back();
  }
});

// The splash: index.html draws it before .NET starts; Home.razor draws the same markup once .NET runs, and Blazor swaps
// the first copy for its own. Start the new copy's animations where the old one had got to, so no stamp lands twice.
// This only sets animation clocks; it never delays the page.
(function () {
  var app = document.getElementById('app');
  var first = app && app.querySelector(':scope > .splash');
  if (!first || !window.MutationObserver || !document.timeline || !first.getAnimations) return;
  // The clock is the paper strip's jolt (no delay, starts with the splash). Read its real start even when this script loads late.
  var line = first.querySelector('.line');
  var jolt = line && line.getAnimations()[0];
  var t0 = document.timeline.currentTime;
  if (jolt) {
    if (jolt.currentTime !== null && jolt.startTime !== null) t0 = document.timeline.currentTime - jolt.currentTime;
    else jolt.ready.then(function (a) { if (a.startTime !== null) t0 = a.startTime; }, function () { });
  }
  var seen = false;
  var mo = new MutationObserver(function (records) {
    for (var i = 0; i < records.length; i++) {
      var added = records[i].addedNodes;
      for (var j = 0; j < added.length; j++) {
        var n = added[j];
        if (n.nodeType !== 1) continue;
        var sp = n.classList.contains('splash') ? n : n.querySelector('.splash');
        if (!sp || sp === first) continue;
        var t = document.timeline.currentTime - t0;
        sp.getAnimations({ subtree: true }).forEach(function (a) { a.currentTime = t; });
        seen = true;
      }
    }
    // Done once the swap is handled, or once the page itself is showing (no splash left). No time limit: a slow start still carries over.
    if (seen || (app.firstElementChild && !app.querySelector('.splash'))) mo.disconnect();
  });
  mo.observe(app, { childList: true, subtree: true });
})();
