$(document).ready(function () {
    // MFA reset and unlock of the user shown on this page (superadmins)
    function mfacall(action, done) {
        var pathArray = window.location.pathname.split( '/' );
        var username = pathArray[pathArray.length -1];
        $.ajax({
            url: '/ajax/user/mfa/' + action + '/' + username,
            type: 'post',
            success: function(answer) {
                bootbox.alert({message: $('<div>').text(answer).html()});
            },
            error: function(XMLHttpRequest) {
                bootbox.alert({message: $('<div>').text(
                                   XMLHttpRequest.responseText).html(),
                               className: "modal modal-danger fade in"});
            }
        });
    };

    $(document).on( 'click', '#mfareset', function () {
        bootbox.confirm({message: "Reset the MFA of this user? They will " +
                                  "enroll again at their next login.",
                         className: "modal modal-danger fade in",
                         callback: function(answer) {
                            if (answer) {
                                mfacall('reset');
                            }
                        }});
    });

    $(document).on( 'click', '#mfaunlock', function () {
        mfacall('unlock');
    });
})
