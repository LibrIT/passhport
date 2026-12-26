$(document).ready(function () {
    $('.disconnect').click(function () {
        var button = $(this)
        bootbox.confirm({
            message: $('<div>').text('Disconnect ' + button.data('name') + '?').html(),
            callback: function (yes) {
                if (!yes) return
                button.prop('disabled', true)
                $.post(button.data('url')).always(function () { window.location.reload() })
            }
        })
    })
})
