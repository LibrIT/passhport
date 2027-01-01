$(document).ready(function () {
    // Previous key of the target shown on this page
    $(document).on( 'click', '.targetkeyuse', function () {
        var pathArray = window.location.pathname.split( '/' );
        var buttons = $('.targetkeyuse').prop('disabled', true);
        function show(text, reload) {
            buttons.prop('disabled', false);
            bootbox.alert({message: $('<div>').text(text).html(),
                           callback: function() {
                               if (reload) { window.location.reload(); }
                           }});
        }
        $.post('/ajax/targetkeys/' + pathArray[pathArray.length -1],
               {key: $(this).attr('data-key')},
               function(answer) { show(answer, true); })
         .fail(function(XMLHttpRequest) {
            show(XMLHttpRequest.responseText || "PaSSHport doesn\'t answer", false);
         });
    });

    // Dedicated SSH keys of the targets: global setting
    $(document).on( 'click', '#targetkeysswitch', function () {
        $.post('/ajax/targetkeys', {enabled: $(this).attr('data-enabled')},
               function() { window.location.reload(); })
         .fail(function(XMLHttpRequest) {
            bootbox.alert({message: $('<div>').text(
                                        XMLHttpRequest.responseText || "PaSSHport doesn\'t answer").html(),
                           className: "modal modal-danger fade in"});
         });
    });
})
