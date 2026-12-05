// The site's only script: the theme choice and the copy buttons. Every page reads and navigates without it.
// It is loaded in <head> without defer, so a stored theme is applied before the first paint.
(function () {
  "use strict";

  var KEY = "theme";
  var root = document.documentElement;

  function stored() {
    try {
      var value = localStorage.getItem(KEY);
      return value === "light" || value === "dark" ? value : null;
    } catch (error) {
      return null; // storage is blocked: follow the system setting
    }
  }

  function systemTheme() {
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  function currentTheme() {
    return root.getAttribute("data-theme") || systemTheme();
  }

  var saved = stored();
  if (saved) {
    root.setAttribute("data-theme", saved);
  }

  function setUpThemeToggle() {
    var button = document.querySelector("[data-theme-toggle]");
    if (!button) {
      return;
    }
    function describe() {
      var next = currentTheme() === "dark" ? "light" : "dark";
      button.setAttribute("aria-label", "Switch to " + next + " theme");
    }
    button.hidden = false;
    describe();
    button.addEventListener("click", function () {
      var next = currentTheme() === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      try {
        localStorage.setItem(KEY, next);
      } catch (error) {
        // the choice then lasts for this page only
      }
      describe();
    });
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return Promise.reject(new Error("clipboard unavailable"));
  }

  function setUpCopyButtons() {
    var buttons = document.querySelectorAll("[data-copy]");
    Array.prototype.forEach.call(buttons, function (button) {
      var block = button.closest(".terminal");
      var code = block && block.querySelector("code");
      var status = block && block.querySelector("[data-copy-status]");
      if (!code || !navigator.clipboard || !window.isSecureContext) {
        return; // the button stays hidden; the text can still be selected
      }
      button.hidden = false;
      button.addEventListener("click", function () {
        copyText(code.textContent.trim()).then(
          function () {
            button.setAttribute("data-copied", "");
            if (status) {
              status.textContent = "Copied";
            }
            window.setTimeout(function () {
              button.removeAttribute("data-copied");
              if (status) {
                status.textContent = "";
              }
            }, 2000);
          },
          function () {
            if (status) {
              status.textContent = "Could not copy. Select the text instead.";
            }
          }
        );
      });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    setUpThemeToggle();
    setUpCopyButtons();
  });
})();
