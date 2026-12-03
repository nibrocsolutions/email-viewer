(function () {
  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form || !form.matches || !form.matches("[data-star]")) {
      return;
    }
    event.preventDefault();
    var body = new FormData(form);
    fetch(form.action, {
      method: "POST",
      body: body,
      headers: { Accept: "application/json" },
    })
      .then(function (response) {
        if (!response.ok) {
          throw new Error("star failed");
        }
        return response.json();
      })
      .then(function (data) {
        var button = form.querySelector("button");
        if (!button) {
          return;
        }
        var on = !!data.starred;
        button.classList.toggle("is-on", on);
        button.setAttribute("aria-pressed", on ? "true" : "false");
        button.setAttribute("aria-label", on ? "Remove star" : "Star");
        var row = form.closest(".row");
        if (row) {
          row.classList.toggle("starred", on);
        }
      })
      .catch(function () {
        form.submit();
      });
  });

  var schedule = document.querySelector("#interval");
  var sentence = document.querySelector("[data-interval-sentence]");
  if (schedule && sentence) {
    schedule.addEventListener("change", function () {
      var option = schedule.options[schedule.selectedIndex];
      var phrase = option && option.getAttribute("data-phrase");
      if (phrase) {
        sentence.textContent = phrase;
      }
    });
  }

  var shell = document.querySelector("[data-pulling]");
  if (shell && shell.getAttribute("data-pulling") === "true") {
    window.setTimeout(function () {
      if (document.activeElement && document.activeElement.tagName === "SELECT") {
        return;
      }
      window.location.reload();
    }, 3000);
  }
})();
