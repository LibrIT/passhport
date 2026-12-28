// tooltip mouseover
$(document).ready(function(){
    $('[data-toggle="tooltip"]').tooltip();   
});

//Flash message fade out. The others stay: errors, code of a new user
$(document).ready(function(){
    setTimeout(function() {
        $('.alert-success[id=flashmessage]').fadeOut('fast');
    }, 10000); // <-- time in milliseconds
});

// Error of an addition, with the reason given by passhportd. text(): the names
// are never interpreted as HTML
function attachFailed(message, request) {
    var body = $('<div>').append($('<p>').text(message));
    var type = request.getResponseHeader("content-type") || "";
    if (type.indexOf("text/plain") === 0) {
        body.append($('<p>').text(request.responseText));
    }
    bootbox.alert({message: body, className: "modal modal-danger fade in"});
}


// Names typed in a field, with commas
function typedNames(id) {
    return document.getElementById(id).value.split(",")
        .map(name => name.trim()).filter(name => name);
}
