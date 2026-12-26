$(document).ready(function () {
    // All the targets are checked in the background
    $('#targetscheck').click(function () {
        var button = $(this).prop('disabled', true).text('Starting...')
        $.post('/ajax/targets/check')
            .done(function () { setTimeout(function () { window.location.reload() }, 3000) })
            .fail(function (request) { button.text(request.responseText || 'passhweb doesn\'t answer') })
    })
})
