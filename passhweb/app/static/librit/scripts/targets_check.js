$(document).ready(function () {
    // All the targets are checked in the background
    $('#targetscheck').click(function () {
        var button = $(this).prop('disabled', true).text('Starting...')
        $.post('/ajax/targets/check')
            .done(function () { setTimeout(function () { window.location.reload() }, 3000) })
            .fail(function (request) { button.text(request.responseText || 'passhweb doesn\'t answer') })
    })

    // Unreachable targets: deletion of the selected ones, by parts
    function selected() { return $('.select:checked').map(function () { return this.value }).get() }
    function count() {
        var n = selected().length
        $('#deleteselected').prop('disabled', !n).text(n ? 'Delete the selected targets: ' + n : 'Delete the selected targets')
        $('#selectall').prop('checked', n > 0 && n === $('.select').length)
    }
    $('#selectall').change(function () { $('.select').prop('checked', this.checked); count() })
    $('.select').change(count)
    count() // boxes kept by the browser after a reload

    function remove(names, total, kept) {
        if (!names.length) {
            if (!kept.length) return window.location.reload()
            return bootbox.alert({message: $('<div>').text('Not deleted, they answered since or see the passhportd logs: ' + kept.join(', ')).html(),
                                  callback: function () { window.location.reload() }})
        }
        $('#deleteselected').text('Deleting: ' + (total - names.length) + ' of ' + total)
        $.post('/ajax/targets/deletedown', {names: JSON.stringify(names.slice(0, 50))})
            .done(function (answer) { remove(names.slice(50), total, kept.concat(answer.kept)) })
            .fail(function (request) {
                bootbox.alert({message: $('<div>').text(request.responseText || 'passhweb doesn\'t answer').html(),
                               callback: function () { window.location.reload() }})
            })
    }

    $('#deleteselected').click(function () {
        var names = selected(), shown = names.slice(0, 10).join(', ') + (names.length > 10 ? ' and ' + (names.length - 10) + ' more' : '')
        bootbox.confirm({
            message: $('<div>').append($('<p>').append($('<strong>').text('Delete ' + names.length + ' target' + (names.length > 1 ? 's' : '') + ' for good?')),
                                       $('<p>').text(shown),
                                       $('<p>').text('The accesses of the users to them are removed. The sessions stay in the log.')).html(),
            buttons: {confirm: {label: 'Delete', className: 'btn-danger'}},
            callback: function (answer) {
                if (!answer) return
                $('#deleteselected, .select, #selectall').prop('disabled', true)
                remove(names, names.length, [])
            }
        })
    })
})
