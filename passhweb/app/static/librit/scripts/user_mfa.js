$(document).ready(function () {
    // MFA reset and unlock of the user shown on this page (superadmins)
    function mfacall(action, data) {
        var pathArray = window.location.pathname.split( '/' );
        var username = pathArray[pathArray.length -1];
        $.ajax({
            url: '/ajax/user/mfa/' + action + '/' + username,
            type: 'post',
            data: data || {},
            success: function(answer) {
                if (action === 'invite') {
                    window.location.reload(); // the code is in the page
                    return;
                }
                bootbox.alert({message: $('<div>').text(answer).html(),
                               callback: function() {
                                   window.location.reload();
                               }});
            },
            error: function(XMLHttpRequest) {
                bootbox.alert({message: $('<div>').text(
                                   XMLHttpRequest.responseText || "PaSSHport doesn\'t answer").html(),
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

    $(document).on( 'click', '#mfainvite', function () {
        bootbox.confirm({message: "Give a new code to this person? Their " +
                                  "password, phone or security key for this site is " +
                                  "forgotten at once: they choose them again with " +
                                  "the code.",
                         callback: function(answer) {
                            if (answer) {
                                mfacall('invite');
                            }
                        }});
    });

    $(document).on( 'click', '.phoneremove', function () {
        var phone = $(this).attr('data-phone');
        bootbox.confirm({message: "Remove this phone? Its codes are refused " +
                                  "at once.<br>" + $('<div>').text(
                                      $(this).attr('data-text')).html(),
                         className: "modal modal-danger fade in",
                         callback: function(answer) {
                            if (answer) {
                                mfacall('removephone', {phone: phone});
                            }
                        }});
    });

    $(document).on( 'click', '.webkeyremove', function () {
        var id = $(this).attr('data-id');
        bootbox.confirm({message: "Remove this security key of the browser? " +
                                  "SSH doesn't change.<br>" + $('<div>').text(
                                      $(this).attr('data-text')).html(),
                         className: "modal modal-danger fade in",
                         callback: function(answer) {
                            if (answer) {
                                mfacall('removekey', {id: id});
                            }
                        }});
    });

    $(document).on('click', '#ssounlink', function () {
        bootbox.confirm('Unlink it? Their next login links the account of the SSO which has this name then. Do it if their account was created again there.', function (answer) {
            if (answer) $.post('/ajax/user/sso/' + window.location.pathname.split('/').pop())
                .done(function () { window.location.reload(); })
                .fail(function (r) { bootbox.alert($('<div>').text(r.responseText || "PaSSHport doesn\'t answer").html()); });
        });
    });

    // Not in the LDAP any more
    $(document).on('click', '[data-gone]', function () {
        var button = $(this);
        bootbox.confirm({message: $('<div>').text(button.attr('data-text')).html(), callback: function (answer) {
            if (!answer) return;
            $.post('/ajax/user/deactivated/' + button.attr('data-gone') + '/' + window.location.pathname.split('/').pop())
                .done(function () { window.location.reload(); })
                .fail(function (r) { bootbox.alert($('<div>').text(r.responseText || "PaSSHport doesn\'t answer").html()); });
        }});
    });

    $(document).on( 'click', '#mfaunlock', function () {
        mfacall('unlock');
    });
})
