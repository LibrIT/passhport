$(document).ready(function () {
    // MFA method of every member of this usergroup (superadmins)
    function batch(dryrun) {
        var pathArray = window.location.pathname.split( '/' );
        var usergroupname = pathArray[pathArray.length -1];
        var data = {"method": $('#mfabatchmethod').val()};
        if (dryrun) {
            data["dryrun"] = "1";
        }
        $.ajax({
            url: '/ajax/usergroup/mfa/' + usergroupname,
            type: 'post',
            data: data,
            success: function(answer) {
                // text(): user names are never interpreted as HTML
                $('#mfabatchresult').text(answer);
            },
            error: function(XMLHttpRequest) {
                $('#mfabatchresult').text(XMLHttpRequest.responseText || "PaSSHport doesn\'t answer");
            }
        });
    };

    $(document).on( 'click', '#mfabatchpreview', function () {
        batch(true);
    });

    $(document).on( 'click', '#mfabatchapply', function () {
        bootbox.confirm({message: "Apply this MFA method to every member " +
                                  "of the usergroup and of its subgroups?",
                         className: "modal modal-danger fade in",
                         callback: function(answer) {
                            if (answer) {
                                batch(false);
                            }
                        }});
    });
})
