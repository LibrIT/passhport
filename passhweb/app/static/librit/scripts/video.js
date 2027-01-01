// Video of a remote desktop: the bastion makes it the first time
$(function () {
    var video = $('#video')

    function ask() {
        $.ajax({url: video.data('src'), headers: {Range: 'bytes=0-0'}, dataType: 'text'})
        .done(function (text, status, request) {
            if (request.status === 202) return setTimeout(ask, 1500)
            $('#wait').remove()
            video.attr('src', video.data('src')).prop('hidden', false)
            $('#keys').prop('hidden', false)
        })
        .fail(function () { $('#wait p').text('This recording can\'t be read.') })
    }
    ask()
})
