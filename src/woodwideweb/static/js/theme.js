(function () {
  var media = window.matchMedia("(prefers-color-scheme: dark)");
  function apply() {
    var stored = localStorage.getItem("www.theme");
    var theme = stored === "light" || stored === "dark" ? stored : media.matches ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", theme);
    window.dispatchEvent(new CustomEvent("www-theme", { detail: theme }));
  }
  window.wwwTheme = {
    get: function () {
      return document.documentElement.getAttribute("data-theme");
    },
    set: function (theme) {
      if (theme) localStorage.setItem("www.theme", theme);
      else localStorage.removeItem("www.theme");
      apply();
    },
  };
  media.addEventListener("change", apply);
  apply();
})();
