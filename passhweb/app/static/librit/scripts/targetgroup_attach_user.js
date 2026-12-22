$(document).ready(function () {

    function sleep(ms) {
          return new Promise(resolve => setTimeout(resolve, ms));
    }

    // Api calls
    async function apicall() {
        addurl = '/ajax/addrm/add/targetgroup/user'
        var pathArray = window.location.pathname.split( '/' );
        var targetgroupname = pathArray[pathArray.length -1];
        toadd = document.getElementById('inputadduser').value.split(",")
        var failed = "Error during the process for this users: "

        // Action on items to add
        toadd.map( function(item) {
            $.ajax({
                url: addurl,
                type: 'post',
                data: Object.assign({"username" : item, "targetgroupname": targetgroupname}, passhportExpires.field('#expiresadduser')),
                error: function(XMLHttpRequest, textStatus, errorThrown) {
                    bootbox.alert({message: $('<div>').text(failed + item).html(),
                                   className: "modal modal-danger fade in",
                                  })
                }
            })
        })
        // Reload
		await sleep(100)
        $('#attachedusers').DataTable().ajax.reload(null,false);
    }


    // Add when pressing enter
    $('#inputadduser').keypress(function(event){
        var keycode = (event.keyCode ? event.keyCode : event.which);
        if(keycode == '13'){
            apicall()
        }
    })


    // Add when clicking add button
    $(document).on( 'click', '#adduser', function () {
        apicall()
    })
})
