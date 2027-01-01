$(document).ready(function () {
    var pathArray = window.location.pathname.split( '/' );
    var eltname = pathArray[pathArray.length -1];
    var elttype = pathArray[pathArray.length -2];

    function text(value) {
        return $('<div>').text(value).html();
    }

    // Api calls
    function apicall() {
        $.post('/ajax/delete/' + elttype + '/' + eltname, function() {
            window.location.href = '/list/' + elttype;
        }).fail(function(XMLHttpRequest) {
            bootbox.alert({message: text(XMLHttpRequest.responseText ||
                                         "PaSSHport doesn't answer"),
                           className: "modal modal-danger fade in"});
        });
    };

    function confirmation(attached) {
        var message = "Are you sure to definitively delete this element?";
        if (attached.length) {
            message += "<br><br>It is attached to: <strong>" +
                       text(attached.join(', ')) + "</strong>.<br>" +
                       "They are kept, only the links are removed.";
        }
        bootbox.confirm({message: message,
                         className: "modal modal-danger fade in",
                         callback: function(answer) {
                            if (answer) {
                                apicall()
                            }
                        }});
    }

    // react when clicking delete button
    $(document).on( 'click', '#delete', function () {
        $.getJSON('/ajax/deletable/' + elttype + '/' + eltname)
            .done(confirmation)
            .fail(function() { confirmation([]); });
    });
})
