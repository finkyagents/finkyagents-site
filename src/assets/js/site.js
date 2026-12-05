// The site's only script: the copy buttons. Every page reads and navigates without it.
(function () {
  "use strict";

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

  document.addEventListener("DOMContentLoaded", setUpCopyButtons);
})();
