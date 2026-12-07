#   Copyright 2026 UCP Authors
#
#   Licensed under the Apache License, Version 2.0 (the "License");
#   you may not use this file except in compliance with the License.
#   You may obtain a copy of the License at
#
#       http://www.apache.org/licenses/LICENSE-2.0
#
#   Unless required by applicable law or agreed to in writing, software
#   distributed under the License is distributed on an "AS IS" BASIS,
#   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#   See the License for the specific language governing permissions and
#   limitations under the License.

"""Capability names the local services tests gate on.

The Local Services Tech Council has not named its capabilities yet. The
charter (#922) proposes the Universal Scheduling Protocol (USP) as the
starting text, so the published USP names are used where USP defines the
behavior. Names for behavior that exists only as a proposal are marked
PROPOSED and are the first thing to change once the council decides.
"""

# Universal Scheduling Protocol 2026-08-20, UCP-Native mode (USP 7.2).
USP_SERVICE = "dev.usp-protocol.services"
AVAILABILITY = "dev.usp-protocol.services.availability"
BOOKINGS = "dev.usp-protocol.services.bookings"
WAITLIST = "dev.usp-protocol.services.waitlist"
PAID_BOOKINGS = "dev.usp-protocol.services.paid_bookings"

# UCP checkout, and the quote extension in draft PR #930 (Working Draft).
CHECKOUT = "dev.ucp.shopping.checkout"
QUOTE = "dev.ucp.common.quote"

# PROPOSED: provisional date holds (discussion #1198, v0.2).
PROVISIONAL_HOLD = "com.meetcarver.provisional_hold"
# PROPOSED: AAppoint's attendance vendor extension (discussion #1199, draft of
# 2026-11-27). The tests also read the #1165 0.3 withdrawal fields from its
# terms; the published draft closes `commitment_terms`
# (additionalProperties: false), so where those fields live is an open
# question for #1165 and #1199, not a settled shape.
ATTENDANCE = "me.aappoint.attendance"
