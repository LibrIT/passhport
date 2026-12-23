// Access expiration of target and targetgroup members (users, usergroups).
// Dates are in the server local time: the quick buttons (+1h, +1d...) use
// the server clock given by the page (#servernow), not the browser one.
var passhportExpires = (function () {
    var offset = 0;

    function pad(n) {
        return (n < 10 ? "0" : "") + n;
    }

    // "YYYY-MM-DDTHH:MM" of a Date, read with the local getters
    function format(d) {
        return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" +
               pad(d.getDate()) + "T" + pad(d.getHours()) + ":" +
               pad(d.getMinutes());
    }

    function init() {
        var span = document.getElementById("servernow");
        if (span && span.dataset.servernow) {
            // Server wall clock read as a browser local date: the offset
            // also absorbs a time zone difference
            var server = new Date(span.dataset.servernow);
            if (!isNaN(server.getTime())) {
                offset = server.getTime() - Date.now();
            }
        }
    }

    // Server local time in "hours" hours ("" for 0: unlimited)
    function fromNow(hours) {
        if (!hours) {
            return "";
        }
        return format(new Date(Date.now() + offset + hours * 3600 * 1000));
    }

    function serverNow() {
        return format(new Date(Date.now() + offset)).replace("T", " ");
    }

    // Value to send for an input: "" when empty
    function value(selector) {
        var v = $(selector).val();
        return v ? v : "";
    }

    // Element (target/targetgroup) and its name, from the page URL
    function page() {
        var path = window.location.pathname.split("/");
        return {element: path[path.length - 2],
                name: decodeURIComponent(path[path.length - 1])};
    }

    // Form data of an add request (adds or updates the relation)
    function addData(kind, member, expires) {
        var p = page();
        var data = {};
        data[kind + "name"] = member;
        data[p.element + "name"] = p.name;
        if (expires !== undefined && expires !== null) {
            data["expires_at"] = expires === "" ? "unlimited" : expires;
        }
        return {url: "/ajax/addrm/add/" + p.element + "/" + kind,
                data: data};
    }

    // {expires_at: ...} of an add form input: empty means unlimited, as
    // the form says, also for a member already attached
    function field(selector) {
        var v = value(selector);
        return {"expires_at": v ? v : "unlimited"};
    }

    // {expires_at: ...} to restore when undoing a removal (date saved on
    // the button before the removal)
    function undoField(button) {
        var v = $(button).data("expires");
        return {"expires_at": v ? v : "unlimited"};
    }

    return {init: init, fromNow: fromNow, serverNow: serverNow,
            value: value, addData: addData, field: field,
            undoField: undoField};
})();


$(document).ready(function () {
    passhportExpires.init();

    // Quick durations next to an expiration input
    $(document).on("click", ".expiresquick", function () {
        $($(this).data("input")).val(
            passhportExpires.fromNow(parseInt($(this).data("hours"), 10)));
    });

    // Edit the expiration of an attached user/usergroup
    $(document).on("click", ".editexpires", function () {
        var row = $(this).parents("tr");
        var table = $(this).parents("table");
        // A removed member (struck out, waiting for Undo) has no access:
        // saving a date would silently give it back
        if (row.find(".table-cell-removed").length) {
            bootbox.alert("This access was removed: use Undo first.");
            return;
        }
        var kind = table.attr("id") === "attachedusergroups" ?
                   "usergroup" : "user";
        var member = row.children("td")[0].innerText.replace(/\n/g, "");
        var current = String(row.find(".expires").data("expires") || "");

        var hours = [[1, "+1h"], [8, "+8h"], [24, "+1d"], [168, "+1w"],
                     [0, "Unlimited"]];
        var quick = hours.map(function (h) {
            return "<button type='button' class='btn btn-outline-secondary " +
                   "btn-sm expiresquick' data-input='#editexpiresinput' " +
                   "data-hours='" + h[0] + "'>" + h[1] + "</button>";
        }).join(" ");
        var message = $("<div>");
        message.append($("<p>").text("Access of " + member +
                       " (server time now: " + passhportExpires.serverNow() +
                       "). Empty: unlimited."));
        message.append("<input id='editexpiresinput' class='form-control " +
                       "mb-2' type='datetime-local' step='60'>");
        message.append($("<div>").html(quick));

        var dialog = bootbox.dialog({
            title: "Access expiration",
            message: message,
            buttons: {
                cancel: {label: "Cancel", className: "btn-secondary"},
                save: {
                    label: "Save",
                    className: "btn-primary",
                    callback: function () {
                        var req = passhportExpires.addData(kind, member,
                                  passhportExpires.value("#editexpiresinput"));
                        $.ajax({
                            url: req.url,
                            type: "post",
                            data: req.data,
                            success: function () {
                                table.DataTable().ajax.reload(null, false);
                            },
                            error: function () {
                                bootbox.alert({
                                    message: $("<div>").text(
                                        "Error while saving the expiration " +
                                        "of " + member).html(),
                                    className: "modal modal-danger fade in"});
                            }
                        });
                    }
                }
            }
        });
        dialog.on("shown.bs.modal", function () {
            $("#editexpiresinput").val(current.substring(0, 16));
        });
    });
});
