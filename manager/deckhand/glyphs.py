"""Icons offered in the picker: names for glyphs in Windows' own icon font."""
GLYPHS = [line.split(" ", 1) for line in """
E768 play start
E769 pause
E71A stop
E892 previous track
E893 next track
E767 volume sound speaker
E74F mute sound off
E992 volume low
E995 volume high
E720 microphone mic
F781 microphone off mute mic
E7F6 headphones
E7F5 speakers
E8D6 music note audio
E8B1 shuffle
E8EE repeat loop
E9E9 equalizer mixer
E714 video camera
E722 camera photo
E8B2 movie film
E7C8 record
E7F4 monitor tv screen
E7F8 laptop
E8EA phone mobile
E765 keyboard
E962 mouse
E7FC game controller
E80F home
E713 settings gear
E721 search find
E72C refresh reload
E72D share
E72E lock
E785 unlock
E7E8 power shut down
E708 moon sleep night
E706 sun brightness
E774 globe web browser internet
E71B link
E715 mail email
E8BD message chat
E717 call phone
E778 hang up end call
E77B person contact
E716 people team
E787 calendar
E823 clock recent history
E916 stopwatch timer
E8A5 document file
E8B7 folder
E838 folder open
E74E save
E8C8 copy
E77F paste clipboard
E8C6 cut scissors
E7A7 undo
E7A6 redo
E74D delete trash
E710 add plus
E738 remove minus
E711 cancel close
E73E check done
E70F edit pencil
E8D2 font text
E790 color palette
E7A8 crop
E8B9 picture image
E771 paint personalize
E756 terminal command prompt
E943 code
EBE8 bug debug
E90F repair wrench tools
E8EF calculator
E950 chip component
E9D9 activity pulse diagnostic
E9D2 chart graph
E81E layers
E8F1 library books
E736 read book
E8FD list
E8A9 grid view apps
E78B new window
E7C4 task view windows
E740 full screen
E73F exit full screen
E921 minimize
E922 maximize
E8A3 zoom in
E71F zoom out
E72B back left
E72A forward right
E74A up
E74B down
E734 star favorite
E735 star filled
EB51 heart
EB52 heart filled
E945 lightning bolt
EA80 light bulb idea
E753 cloud
E896 download
E898 upload
E749 print
E702 bluetooth
E701 wifi
E709 airplane mode
E804 car
E707 location map pin
E7BF shopping cart
E719 store shop bag
EA18 shield security
E7BA warning
E946 info
E897 help question
E7C1 flag
E8EC tag label
E718 pin
E723 attach paperclip
E76E emoji smile
E8E1 thumbs up like
E8E0 thumbs down dislike
E8AB switch swap
E712 more dots
E7EF admin user shield
E9F5 robot processing
E128 globe world
EC4A speed gauge
E7B8 package box
E8C9 important
E785 open lock
EA8F bell notification
E7ED silent bell off
""".strip().splitlines()]
_seen = set()
GLYPHS = [g for g in GLYPHS if not (g[0] in _seen or _seen.add(g[0]))]
