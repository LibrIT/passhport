// Names proposed in the fields "Attach new ..." (several names, with commas)
$(document).ready(function () {
    var fields = {inputadduser: "user", inputaddmanager: "user",
                  inputaddusergroup: "usergroup", inputaddtarget: "target",
                  inputaddtargetgroup: "targetgroup"};

    $.each(fields, function (id, element) {
        var input = $('#' + id);
        if (!input.length) {
            return;
        }
        var names = null;  // asked when the field is used
        var menu = $('<div class="dropdown-menu names" role="listbox">');
        input.attr("autocomplete", "off").closest(".input-group").append(menu);

        // [names already typed, the one being typed]
        function typed() {
            var words = input.val().split(",");
            return [words.slice(0, -1).map(w => w.trim()), words.pop().trim()];
        }

        function close() {
            menu.removeClass("show").empty();
        }

        function open() {
            var [before, word] = typed();
            var search = word.toLowerCase();
            var found = (names || []).filter(name =>
                name.toLowerCase().includes(search) && !before.includes(name));
            close();
            if (!found.length || found.includes(word)) {
                return;
            }
            // First the names which start like the text
            found.sort((a, b) => b.toLowerCase().startsWith(search) -
                                 a.toLowerCase().startsWith(search));
            found.slice(0, 50).forEach(name => menu.append(
                $('<button type="button" class="dropdown-item" tabindex="-1" role="option">')
                    .text(name)));
            if (word) {
                menu.children().first().addClass("active");
            }
            menu.addClass("show").scrollTop(0);
        }

        function choose(name) {
            input.val(typed()[0].concat(name).join(", ")).focus();
            close();
        }

        input.on("focus input click", function () {
            if (names) {
                open();
            } else {
                names = [];
                $.getJSON("/ajax/namelist/" + element, function (answer) {
                    names = answer.map(a => a.value);
                    if (input.is(":focus")) {
                        open();
                    }
                }).fail(function () { names = null; });
            }
        });
        input.on("blur", close);
        // mousedown: before the field loses the focus
        menu.on("mousedown", function (event) { event.preventDefault(); });
        menu.on("click", ".dropdown-item", function () {
            choose($(this).text());
        });
        input.on("keydown", function (event) {
            var active = menu.children(".active");
            if (event.key === "Escape") {
                close();
            } else if ((event.key === "Enter" || event.key === "Tab") &&
                       active.length) {
                event.preventDefault();
                choose(active.text());
            } else if ((event.key === "ArrowDown" || event.key === "ArrowUp") &&
                       menu.hasClass("show")) {
                event.preventDefault();
                var next = event.key === "ArrowDown" ?
                    (active.length ? active.next() : menu.children().first()) :
                    active.prev();
                if (next.length) {
                    active.removeClass("active");
                    next.addClass("active")[0].scrollIntoView({block: "nearest"});
                }
            }
        });
    });
});
