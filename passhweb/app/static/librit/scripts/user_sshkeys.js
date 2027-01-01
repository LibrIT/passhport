$(document).ready(function () {
    // Additional SSH keys of the user shown on this page (superadmins)
    function text(value) {
        return $('<div>').text(value).html();
    }

    function keycall(action, data) {
        var pathArray = window.location.pathname.split( '/' );
        var username = pathArray[pathArray.length -1];
        $('#sshkeyadd').prop('disabled', true);
        $.ajax({
            url: '/ajax/user/sshkey/' + action + '/' + username,
            type: 'post',
            data: data,
            success: function() {
                window.location.reload();
            },
            error: function(XMLHttpRequest) {
                $('#sshkeyadd').prop('disabled', false);
                bootbox.alert({message: text(XMLHttpRequest.responseText || "PaSSHport doesn\'t answer"),
                               className: "modal modal-danger fade in"});
            }
        });
    };

    $(document).on( 'click', '#sshkeyadd', function () {
        var sshkey = $('#newsshkey').val().trim();
        if (sshkey) {
            keycall('add', {sshkey: sshkey,
                            comment: $('#newsshkeycomment').val()});
        } else {
            $('#newsshkey').focus();
        }
    });

    $(document).on( 'click', '.sshkeyremove', function () {
        var hash = $(this).attr('data-hash');
        var last = $(this).attr('data-last');
        bootbox.confirm({message: (last ?
                                  "Remove the last key? No more SSH: this " +
                                  "person will only use the browser, with " +
                                  "their phone or a security key.<br>" :
                                  "Remove this key? The user can't log in " +
                                  "with it any more.<br>") +
                                  text($(this).attr('data-comment')) +
                                  "<br>SHA256:" + text(hash.replace(/-/g, '+').replace(/_/g, '/')) +
                                  ($('.webkeyremove').length ?
                                  "<br>Stolen? Remove also the security " +
                                  "keys of the browser which this person " +
                                  "doesn't know." : ""),
                         className: "modal modal-danger fade in",
                         callback: function(answer) {
                            if (answer) {
                                keycall('remove', last ? {sshkeyhash: hash, web: 1} :
                                                 {sshkeyhash: hash});
                            }
                        }});
    });
})
